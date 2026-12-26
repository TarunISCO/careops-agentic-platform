from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    app_name: str = "CareOps Copilot"
    company_name: str = "Northwind Health"

    jwt_secret: SecretStr
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "careops-copilot"
    jwt_access_ttl_minutes: int = 15
    jwt_refresh_ttl_days: int = 7
    jwt_refresh_reuse_grace_seconds: int = 60

    encryption_key: SecretStr
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["http://localhost:3000"])

    database_url: str
    db_pool_size: int = 10
    db_max_overflow: int = 20

    redis_url: str = "redis://localhost:6379/0"
    qdrant_url: str = "http://localhost:6333"

    smtp_host: str = "localhost"
    smtp_port: int = 1025

    langfuse_host: str | None = None
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None

    ollama_base_url: str = "http://localhost:11434"

    # name -> Streamable HTTP URL of each MCP server (mock enterprise systems)
    mcp_servers: dict[str, str] = Field(
        default_factory=lambda: {
            "ticketing": "http://localhost:8100/ticketing/mcp",
            "notifications": "http://localhost:8100/notifications/mcp",
        }
    )
    # Data minimisation: scrub PHI patterns from tool output before it is sent to an LLM.
    phi_redact_llm_context: bool = True

    bootstrap_admin_email: str = "admin@careops.local"
    bootstrap_admin_password: SecretStr = SecretStr("ChangeMe!2026")

    # Agent runtime guardrails
    agent_max_steps: int = 25
    agent_tool_timeout_seconds: float = 60.0
    agent_max_tool_retries: int = 2
    approval_ttl_hours: int = 24

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        if isinstance(v, str) and not v.startswith("["):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @field_validator("jwt_secret")
    @classmethod
    def _strong_secret(cls, v: SecretStr) -> SecretStr:
        if len(v.get_secret_value()) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters")
        return v

    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_host and self.langfuse_public_key and self.langfuse_secret_key)

    @property
    def psycopg_dsn(self) -> str:
        """Plain libpq DSN (for LangGraph's Postgres checkpointer)."""
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
