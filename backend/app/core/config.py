from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        extra="ignore",
        hide_input_in_errors=True,
    )

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_db: str = "knowledge_lab"
    postgres_user: str = "knowledge_lab"
    postgres_password: SecretStr
    kl_env: Literal["development", "production"] = "development"
    kl_public_origin: str = "http://localhost:5173"
    kl_allow_registration: bool = False
    kl_session_hours: int = Field(72, ge=1, le=720)
    kl_upload_max_bytes: int = Field(10 * 1024**2, ge=1024, le=20 * 1024**2)
    kl_storage_max_bytes: int = Field(256 * 1024**2, ge=1024, le=8 * 1024**3)

    @model_validator(mode="after")
    def validate_deployment(self) -> "Settings":
        origin = urlsplit(self.kl_public_origin)
        if (
            origin.scheme not in {"http", "https"}
            or not origin.hostname
            or origin.username is not None
            or origin.path
            or origin.query
            or origin.fragment
        ):
            raise ValueError("KL_PUBLIC_ORIGIN must be an origin without a trailing slash")
        password = self.postgres_password.get_secret_value()
        if len(password) < 16 or password == "replace-with-a-random-password":
            raise ValueError(
                "Set POSTGRES_PASSWORD to a generated password (at least 16 characters)"
            )
        if self.production and origin.scheme != "https":
            raise ValueError("Production requires an HTTPS origin")
        if self.kl_storage_max_bytes < self.kl_upload_max_bytes:
            raise ValueError("Storage quota must fit at least one maximum-size upload")
        return self

    @property
    def production(self) -> bool:
        return self.kl_env == "production"

    @property
    def allowed_origins(self) -> set[str]:
        if self.production:
            return {self.kl_public_origin}
        return {self.kl_public_origin, "http://localhost:5173", "http://127.0.0.1:5173"}

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
