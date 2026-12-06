from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.service import Service
from app.schemas.service import CreateServiceRequest
from app.services.generator import generate_fastapi_service
from app.services.kubernetes import deploy_service


class DuplicateServiceError(Exception):
    pass


def create_service(
    db: Session,
    payload: CreateServiceRequest,
    cluster: str,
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
        archive = generate_fastapi_service(service.name)
        with deploy_service(service.name, archive, cluster) as workload:
            result = {
                "id": service.id,
                "name": service.name,
                "runtime": service.runtime,
                **workload,
            }
            db.commit()
    except Exception:
        db.rollback()
        raise
    return result
