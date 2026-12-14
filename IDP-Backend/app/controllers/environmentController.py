from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from app.db.dependencies import get_db
from app.schemas.service import SaveEnvironmentRequest
from app.services.kubernetes import (
    DeploymentNotFoundError,
    WorkloadError,
    environment_variable_names,
    save_environment_variables,
)
from app.services.service import get_workload_reference


class EnvironmentRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                return await handler(request)
            except RequestValidationError:
                raise HTTPException(
                    status_code=422,
                    detail="Provide valid environment variable names and string values.",
                ) from None

        return handle


router = APIRouter(prefix="/services/{service_id}/environment-variables", route_class=EnvironmentRoute)


def require_workload(service_id: int, db: Session = Depends(get_db)) -> tuple[str, str, str]:
    reference = get_workload_reference(db, service_id)
    if reference is None:
        raise HTTPException(status_code=404, detail="No Kubernetes workload found for this service.")
    return reference


@router.get("")
def list_environment_variables(reference: tuple[str, str, str] = Depends(require_workload)):
    try:
        return {"names": environment_variable_names(*reference)}
    except WorkloadError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.patch("")
def update_environment_variables(
    payload: SaveEnvironmentRequest,
    reference: tuple[str, str, str] = Depends(require_workload),
):
    values = {key: value.get_secret_value() for key, value in payload.variables.items()}
    try:
        return {"names": save_environment_variables(*reference, values)}
    except DeploymentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WorkloadError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
