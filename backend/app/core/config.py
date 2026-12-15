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
    kl_llm_base: str = ""
    kl_llm_key: SecretStr = SecretStr("")
    kl_llm_model: str = ""
    kl_embed_base: str = ""
    kl_embed_key: SecretStr = SecretStr("")
    kl_embed_model: str = ""
    kl_embed_dimension: int = Field(0, ge=0, le=8192)
    kl_rerank_base: str = ""
    kl_rerank_key: SecretStr = SecretStr("")
    kl_rerank_model: str = ""
    kl_ai_timeout: int = Field(60, ge=3, le=180)
    kl_ai_max_tokens: int = Field(4096, ge=128, le=16384)
    kl_chat_max_tokens: int = Field(4096, ge=128, le=16384)
    kl_reason_max_tokens: int = Field(8192, ge=128, le=16384)
    kl_reason_timeout: int = Field(180, ge=3, le=240)
    kl_web_search_enabled: bool = True
    kl_ai_temperature: float = Field(0.1, ge=0, le=1)
    kl_chunk_size: int = Field(640, ge=160, le=1800)
    kl_chunk_overlap: int = Field(72, ge=0, le=600)
    kl_top_k: int = Field(6, ge=1, le=16)
    kl_similarity: float = Field(0.5, ge=0, le=1)
    kl_context_chars: int = Field(6500, ge=1000, le=24000)
    kl_web_timeout: int = Field(12, ge=3, le=30)

    @model_validator(mode="after")
    def validate_deployment(self) -> "Settings":
        if self.kl_chunk_overlap >= self.kl_chunk_size:
            raise ValueError("KL_CHUNK_OVERLAP must be smaller than KL_CHUNK_SIZE")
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
