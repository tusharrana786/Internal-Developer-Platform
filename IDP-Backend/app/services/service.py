from contextlib import nullcontext

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.service import Service, ServiceRepository, ServiceWorkload
from app.schemas.service import CreateServiceRequest
from app.services import generator
from app.services.generator import generate_fastapi_service
from app.services.github import GitHubProvisioner
from app.services.kubernetes import deploy_service, scale_deployment, workload_logs, workload_status, workload_url


class DuplicateServiceError(Exception):
    pass


def artifact_directory(db):
    uid = db.info.get("scope", {}).get("uid")
    return generator.GENERATED_DIR / "_teams" / uid if uid else generator.GENERATED_DIR


def scoped(db, query):
    scope = db.info.get("scope")
    if not scope:
        return query
    if scope.get("legacy"):
        return query.where(~Service.workload.has(ServiceWorkload.namespace.startswith("idp-team-")))
    return query.where(Service.workload.has(
        (ServiceWorkload.namespace == scope["namespace"]) & (ServiceWorkload.context == scope["context"])
    ))


def create_service(
    db: Session,
    payload: CreateServiceRequest,
    cluster: str,
    github: GitHubProvisioner | None = None,
):
    service = Service(
        name=payload.name,
        runtime=payload.runtime,
    )

    db.add(service)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if db.query(Service.id).filter_by(name=payload.name).first() is not None:
            raise DuplicateServiceError(payload.name) from exc
        raise

    try:
        namespace = db.info.get("scope", {}).get("namespace")
        options = {"directory": artifact_directory(db)} if namespace else {}
        archive = generate_fastapi_service(service.name, payload.autoscaling, **options)
        with (
            deploy_service(service.name, archive, cluster, namespace) as workload,
            (github.provision(service.name, archive, cluster, workload) if github else nullcontext()) as repository_url,
        ):
            service.workload = ServiceWorkload(
                context=workload["context"], namespace=workload["namespace"], image=workload["image"],
            )
            if repository_url:
                service.repository = ServiceRepository(url=repository_url)
            result = {
                "id": service.id,
                "name": service.name,
                "runtime": service.runtime,
                **workload,
                "repository_url": repository_url,
                "status": "Pending",
            }
            db.commit()
    except Exception:
        db.rollback()
        raise
    return result


def list_services(db: Session):
    records = db.scalars(
        scoped(db, select(Service)).options(joinedload(Service.workload), joinedload(Service.repository)).order_by(Service.id)
    ).all()
    services = [
        {
            "id": record.id,
            "name": record.name,
            "runtime": record.runtime,
            "context": record.workload.context if record.workload else None,
            "namespace": record.workload.namespace if record.workload else None,
            "image": record.workload.image if record.workload else None,
            "repository_url": record.repository.url if record.repository else None,
        }
        for record in records
    ]
    db.rollback()

    for service in services:
        url = None
        if service["context"] and service["namespace"]:
            status, detail, desired, available = workload_status(
                service["context"], service["namespace"], service["name"],
            )
            if not service["namespace"].startswith("idp-team-"):
                url = workload_url(service["context"], service["namespace"], service["name"])
        else:
            status, detail = "Unknown", "This catalog entry predates workload tracking."
            desired = available = None
        service.update(
            status=status, detail=detail, service_name=service["name"], url=url,
            desired_replicas=desired, available_replicas=available,
        )
    return services


def get_workload_reference(db: Session, service_id: int) -> tuple[str, str, str] | None:
    service = db.scalar(scoped(db, select(Service)).options(joinedload(Service.workload)).where(Service.id == service_id))
    if service is None or service.workload is None:
        return None

    reference = service.workload.context, service.workload.namespace, service.name
    db.rollback()
    return reference


def get_service_logs(db: Session, service_id: int):
    reference = get_workload_reference(db, service_id)
    if reference is not None:
        return workload_logs(*reference)


def scale_service(db: Session, service_id: int, replicas: int) -> int | None:
    reference = get_workload_reference(db, service_id)
    if reference is not None:
        return scale_deployment(*reference, replicas)
