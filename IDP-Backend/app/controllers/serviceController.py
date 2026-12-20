from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.dependencies import get_db
from app.schemas.service import ScalingOptions, CreateServiceRequest, GenerateServiceRequest, ScaleServiceRequest, ServiceName
from app.services.generator import generate_fastapi_service
from app.services.github import GitHubProvisioner, RepositoryError, RepositoryExistsError
from app.services.kubernetes import ScalingConflict, configure_scaling, DeploymentNotFoundError, WorkloadError
from app.services.service import artifact_directory, get_workload_reference, DuplicateServiceError, create_service, get_service_logs, list_services, scale_service

router = APIRouter()


@router.get("/services")
def list_services_endpoint(db: Session = Depends(get_db)):
    return list_services(db)


@router.get("/services/{service_id}/logs")
def service_logs_endpoint(service_id: int, response: Response, db: Session = Depends(get_db)):
    try:
        logs = get_service_logs(db, service_id)
    except WorkloadError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if logs is None:
        raise HTTPException(status_code=404, detail="No Kubernetes workload found for this service.")
    response.headers["Cache-Control"] = "no-store"
    return logs


@router.patch("/services/{service_id}/scale")
def scale_service_endpoint(service_id: int, payload: ScaleServiceRequest, db: Session = Depends(get_db)):
    try:
        replicas = scale_service(db, service_id, payload.replicas)
    except ScalingConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DeploymentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WorkloadError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if replicas is None:
        raise HTTPException(status_code=404, detail="No Kubernetes workload found for this service.")
    return {"replicas": replicas}


@router.post("/services")
def create_service_endpoint(
    payload: CreateServiceRequest,
    db: Session = Depends(get_db),
):
    token = settings.github_provisioning_token
    if not settings.github_organization and not token:
        github = None
    elif not settings.github_organization or not token or not token.get_secret_value():
        raise HTTPException(status_code=503, detail="Configure GitHub organization and provisioning token on the backend.")
    else:
        github = GitHubProvisioner(settings.github_organization, token.get_secret_value())
    try:
        return create_service(db=db, payload=payload, cluster=settings.kind_cluster_name, github=github)
    except DuplicateServiceError as exc:
        raise HTTPException(status_code=409, detail="A service with that name already exists.") from exc
    except RepositoryExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (WorkloadError, RepositoryError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/services/generate")
def generate_service_endpoint(
    payload: GenerateServiceRequest, db: Session = Depends(get_db),
):
    zip_path = generate_fastapi_service(payload.name, payload.autoscaling, directory=artifact_directory(db))
    return {
        "service_name": payload.name,
        "download_url": f"/services/download/{payload.name}",
        "zip_path": str(zip_path),
    }


@router.get("/services/download/{service_name}")
def download_service_zip(service_name: ServiceName, db: Session = Depends(get_db)):
    zip_path = artifact_directory(db) / f"{service_name}.zip"
    if zip_path.is_symlink() or not zip_path.is_file():
        raise HTTPException(status_code=404, detail="Generated service zip not found")
    return FileResponse(
        path=str(zip_path),
        filename=f"{service_name}.zip",
        media_type="application/zip",
    )


def scaling_response(db, service_id, payload=None):
    reference = get_workload_reference(db, service_id)
    if not reference:
        raise HTTPException(status_code=404, detail="No Kubernetes workload found for this service.")
    try:
        return configure_scaling(*reference, payload)
    except ScalingConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except WorkloadError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/services/{service_id}/autoscaling")
def read_scaling(service_id: int, db: Session = Depends(get_db)):
    return scaling_response(db, service_id)


@router.put("/services/{service_id}/autoscaling")
def update_scaling(service_id: int, payload: ScalingOptions, db: Session = Depends(get_db)):
    return scaling_response(db, service_id, payload)
