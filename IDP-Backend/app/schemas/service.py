from typing import Annotated, Literal

from pydantic import model_validator, AfterValidator, BaseModel, Field, SecretStr, StringConstraints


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


class Autoscaling(BaseModel):
    min_replicas: int = Field(default=2, strict=True, ge=1)
    max_replicas: int = Field(default=10, strict=True, ge=1, le=2147483647)
    target_cpu: int = Field(default=70, strict=True, ge=1, le=100)

    @model_validator(mode="after")
    def check_range(self):
        if self.min_replicas > self.max_replicas:
            raise ValueError("Minimum replicas must not exceed maximum replicas")
        return self


class ScalingOptions(BaseModel):
    autoscaling: Autoscaling | None = None


class CreateServiceRequest(ScalingOptions):
    name: ServiceName
    runtime: Literal["fastapi"]


class GenerateServiceRequest(ScalingOptions):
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
