from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        extra="ignore",
    )

    idp_users: dict[str, SecretStr] = {}
    idp_admins: list[str] = []
    idp_network_policy_verified: bool = False
    app_name: str = "Internal Development Platform"
    database_url: SecretStr
    kind_cluster_name: str = "kind"
    github_organization: str = Field(default="", pattern=r"^([A-Za-z0-9]+(-[A-Za-z0-9]+)*)?$")
    github_provisioning_token: SecretStr | None = None


settings = Settings()
