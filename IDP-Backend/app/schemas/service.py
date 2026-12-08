from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, StringConstraints


WINDOWS_RESERVED_NAMES = {"con", "prn", "aux", "nul"} | {
    f"{prefix}{number}" for prefix in ("com", "lpt") for number in range(1, 10)
}


def reject_reserved_name(name: str) -> str:
    if name in WINDOWS_RESERVED_NAMES:
        raise ValueError("Service name is reserved by Windows")
    return name


ServiceName = Annotated[
    str,
    StringConstraints(max_length=63, pattern=r"^[a-z]([a-z0-9-]*[a-z0-9])?$"),
    AfterValidator(reject_reserved_name),
]


class CreateServiceRequest(BaseModel):
    name: ServiceName
    runtime: Literal["fastapi"]


class GenerateServiceRequest(BaseModel):
    name: ServiceName
    runtime: str | None = None


class ScaleServiceRequest(BaseModel):
    replicas: int = Field(strict=True, ge=0, le=2_147_483_647)
