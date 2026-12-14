from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, SecretStr, StringConstraints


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


def validate_environment_value(value: SecretStr) -> SecretStr:
    raw = value.get_secret_value()
    if "\x00" in raw:
        raise ValueError("Environment values cannot contain null characters")
    raw.encode("utf-8")
    return value


EnvironmentName = Annotated[str, StringConstraints(max_length=253, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")]
EnvironmentValue = Annotated[SecretStr, AfterValidator(validate_environment_value)]


class SaveEnvironmentRequest(BaseModel):
    variables: dict[EnvironmentName, EnvironmentValue] = Field(min_length=1)
