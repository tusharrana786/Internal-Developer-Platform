from pydantic import BaseModel


class CreateServiceRequest(BaseModel):
    name: str
    runtime: str


class GenerateServiceRequest(BaseModel):
    name: str
    runtime: str | None = None