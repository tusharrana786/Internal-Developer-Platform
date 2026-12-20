import logging
from contextlib import contextmanager
from secrets import compare_digest
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.dependencies import get_db
from app.models.service import ServiceWorkload, Team
from app.services.kubernetes import KUBERNETES_ERRORS
from app.services.tenants import TIMEOUT, check_empty, configure, remove_namespace, verify_namespace

router = APIRouter(prefix="/teams")
Database = Annotated[Session, Depends(get_db)]
logger = logging.getLogger(__name__)


class TeamSpec(BaseModel):
    name: str = Field(max_length=50, pattern=r"^[a-z]([a-z0-9-]*[a-z0-9])?$")
    cpu: int = Field(strict=True, ge=1, le=10000)
    memory_gib: int = Field(strict=True, ge=1, le=100000)
    members: dict[Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9@._+-]*$")],
                  Literal["developer", "viewer"]] = Field(min_length=1)


def identity(auth: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False))):
    if auth:
        matches = [user for user, token in settings.idp_users.items()
                   if len(token.get_secret_value()) >= 32 and
                   compare_digest(token.get_secret_value().encode(), auth.credentials.encode())]
        if len(matches) == 1:
            return matches[0]
    raise HTTPException(401, "Enter a valid platform token.")


def admin(user=Depends(identity)):
    if user not in settings.idp_admins:
        raise HTTPException(403, "Platform administrator required.")


def context():
    return f"kind-{settings.kind_cluster_name}"


@contextmanager
def cluster():
    try:
        with config.new_client_from_config(context=context(), persist_config=False) as api:
            yield api
    except KUBERNETES_ERRORS as exc:
        logger.exception("Team provisioning failed")
        if isinstance(exc, ApiException) and exc.status == 409:
            raise HTTPException(409, "Kubernetes resource already exists.") from exc
        raise HTTPException(503, "Check Kubernetes connectivity and platform permissions.") from exc


def lookup(db, name, lock=False):
    query = select(Team).where(Team.name == name, Team.context == context())
    team = db.scalar(query.with_for_update() if lock else query)
    if not team:
        raise HTTPException(404, "Team not found.")
    return team


def authorize(request: Request, db: Database, user=Depends(identity), x_team: str = Header()):
    privileged = user in settings.idp_admins
    if x_team == "_legacy" and privileged:
        db.info["scope"] = {"legacy": True}
        if request.method == "POST":
            raise HTTPException(403, "Select a team first.")
        return
    team = lookup(db, x_team, lock=request.method != "GET")
    role = team.members.get(user)
    if not privileged and (not role or (role != "developer" and request.method != "GET")):
        raise HTTPException(403, "Team access denied.")
    if not settings.idp_network_policy_verified:
        raise HTTPException(503, "Verify network policy enforcement first.")
    with cluster() as api:
        verify_namespace(client.CoreV1Api(api), team)
    db.info["scope"] = {"namespace": team.namespace, "context": team.context, "uid": team.uid}


@router.get("")
def teams(db: Database, user=Depends(identity)):
    privileged = user in settings.idp_admins
    return {"user": user, "admin": privileged,
            "users": sorted(settings.idp_users.keys() - settings.idp_admins) if privileged else [],
            "teams": [{"name": t.name, "namespace": t.namespace, "cpu": t.cpu,
                       "memory_gib": t.memory_gib, "members": t.members if privileged else {},
                       "role": "admin" if privileged else t.members[user]}
                      for t in db.scalars(select(Team).where(Team.context == context()).order_by(Team.name))
                      if privileged or user in t.members]}


def validate(spec):
    if spec.members.keys() & settings.idp_admins:
        raise HTTPException(422, "Platform administrators already have access to every team. Assign only non-admin users.")
    if not settings.idp_network_policy_verified:
        raise HTTPException(503, "Verify network policy enforcement first.")
    if spec.members.keys() - settings.idp_users.keys():
        raise HTTPException(422, "Unknown member.")


@router.post("", status_code=201, dependencies=[Depends(admin)])
def create(spec: TeamSpec, db: Database):
    validate(spec)
    team = Team(**spec.model_dump(), namespace=f"idp-team-{spec.name}", context=context())
    with cluster() as api:
        core = client.CoreV1Api(api)
        ns = core.create_namespace({"metadata": {"name": team.namespace, "labels": {
            "idp.local/team": team.name, "pod-security.kubernetes.io/enforce": "restricted"}}}, **TIMEOUT)
        team.uid = ns.metadata.uid
        try:
            db.add(team)
            db.flush()
            configure(api, team, initial=True)
            db.commit()
        except Exception as error:
            db.rollback()
            remove_namespace(core, team)
            if isinstance(error, IntegrityError):
                raise HTTPException(409, "Team already exists.") from error
            raise
    return {"name": spec.name, "namespace": ns.metadata.name}


@router.put("/{name}", dependencies=[Depends(admin)])
def update(name: str, spec: TeamSpec, db: Database):
    validate(spec)
    if spec.name != name:
        raise HTTPException(422, "Team names are immutable.")
    team = lookup(db, name, True)
    with cluster() as api:
        verify_namespace(client.CoreV1Api(api), team)
        previous = team.cpu, team.memory_gib, team.members
        team.cpu, team.memory_gib, team.members = spec.cpu, spec.memory_gib, spec.members
        try:
            configure(api, team, initial=False)
            db.commit()
        except Exception:
            team.cpu, team.memory_gib, team.members = previous
            configure(api, team, initial=False)
            raise
    return {"name": name}


@router.delete("/{name}", dependencies=[Depends(admin)])
def delete(name: str, confirm: str, db: Database):
    team = lookup(db, name, True)
    if confirm != name or db.scalar(select(ServiceWorkload.service_id).filter_by(namespace=team.namespace)):
        raise HTTPException(409, "Confirm the exact team name and remove catalog applications first.")
    with cluster() as api:
        core = client.CoreV1Api(api)
        verify_namespace(core, team)
        check_empty(api, team.namespace)
        remove_namespace(core, team)
        db.delete(team)
        db.commit()
    return {"deleting": name}
