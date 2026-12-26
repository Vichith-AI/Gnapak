from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Gnapak Context Engine"
    app_env: Literal["development", "test", "staging", "production"] = "development"
    debug: bool = True
    log_level: str = "INFO"

    api_host: str = "0.0.0.0"
    api_port: int = 8000
    mcp_host: str = "0.0.0.0"
    mcp_port: int = 8001
    web_url: str = "http://localhost:3000"
    api_base_url: str = "http://localhost:8000"
    mcp_public_url: str = "http://localhost:8001/mcp"
    allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    jwt_secret_key: str = "dev-jwt-secret-key-gnapak-context-engine-2026-local"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 120
    jwt_refresh_token_expire_days: int = 14
    api_key_hmac_secret: str = "dev-api-key-hmac-secret-gnapak-context-engine-2026"

    auth_ip_rate_limit_rpm: int = 60
    allow_registration: bool = True
    # Set only when every request arrives through a proxy that sets it (e.g. cf-connecting-ip)
    client_ip_header: str | None = None
    auth_account_rate_limit_rpm: int = 10

    database_url: str = "postgresql+asyncpg://gnapak_app:gnapak_dev_app@127.0.0.1:5432/gnapak"
    database_admin_url: str = (
        "postgresql+asyncpg://gnapak_admin:gnapak_dev_admin@127.0.0.1:5432/gnapak"
    )
    test_database_url: str = (
        "postgresql+asyncpg://gnapak_app:gnapak_dev_app@127.0.0.1:5432/gnapak_test"
    )
    test_database_admin_url: str = (
        "postgresql+asyncpg://gnapak_admin:gnapak_dev_admin@127.0.0.1:5432/gnapak_test"
    )

    redis_url: str = "redis://127.0.0.1:6379/0"

    storage_backend: Literal["local", "s3"] = "local"
    local_storage_path: str = "./storage"
    s3_bucket_name: str = "gnapak-documents"
    s3_region: str = "us-east-1"
    s3_endpoint_url: str | None = None
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None

    embedding_provider: Literal[
        "sentence_transformers", "openai_compatible", "bedrock", "hash_fallback"
    ] = "sentence_transformers"
    bedrock_region: str = "ap-south-1"
    embedding_model_name: str = "BAAI/bge-m3"
    embedding_dimension: int = 1024
    embedding_device: str = "auto"

    reranker_provider: Literal["cross_encoder", "jina", "lexical_fallback"] = "cross_encoder"
    reranker_model_name: str = "BAAI/bge-reranker-v2-m3"
    jina_api_key: str | None = None

    llm_provider: Literal["openai_compatible", "heuristic"] = "heuristic"
    llm_model_name: str = ""
    llm_api_key: str | None = None
    llm_base_url: str | None = None

    chunk_child_target_tokens: int = 512
    chunk_child_overlap_tokens: int = 64
    chunk_parent_target_tokens: int = 1800

    otel_service_name: str = "gnapak-context-engine"
    otel_exporter_otlp_endpoint: str | None = None

    max_extraction_chunks: int = 500

    @model_validator(mode="after")
    def _refuse_development_secrets_in_deployments(self) -> "Settings":
        if self.app_env not in ("staging", "production"):
            return self
        problems = []
        for name in ("jwt_secret_key", "api_key_hmac_secret"):
            value = getattr(self, name)
            if value == type(self).model_fields[name].default or len(value) < 32:
                problems.append(f"{name.upper()} must be a unique secret of 32+ characters")
        for name in ("database_url", "database_admin_url"):
            if "gnapak_dev_" in getattr(self, name):
                problems.append(f"{name.upper()} still uses a development password")
        if problems:
            raise ValueError("Unsafe configuration: " + "; ".join(problems))
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
