import re
from functools import lru_cache
from typing import Annotated

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import AfterValidator, BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../../.env"), extra="ignore")

    database_url: str = "postgresql://careops:careops-dev-password@localhost:5433/careops"
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    mail_from: str = "careops-copilot@northwind-health.example"
    mail_allowed_domains: list[str] = ["northwind-health.example", "careops.local"]
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8100
    # Host headers accepted by the DNS-rebinding guard (e.g. the compose service name).
    mcp_allowed_hosts: list[str] = ["localhost:*", "127.0.0.1:*", "mcp:*"]

    @property
    def psycopg_dsn(self) -> str:
        return self.database_url.replace("postgresql+psycopg://", "postgresql://")


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_pool() -> ConnectionPool:
    # Sync pool used from worker threads: independent of the event loop flavour (incl. Windows Proactor).
    return ConnectionPool(
        get_settings().psycopg_dsn, min_size=1, max_size=8, kwargs={"row_factory": dict_row}, open=True
    )


class Actor(BaseModel):
    """Identity injected by the CareOps tool gateway (never chosen by the LLM)."""

    user_id: str | None = None
    run_id: str | None = None

    @property
    def label(self) -> str:
        return f"agent:{self.run_id}" if self.run_id else (self.user_id or "unknown")


_EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)


def _email(v: str) -> str:
    v = v.strip()
    if len(v) > 254 or not _EMAIL_RE.match(v):
        raise ValueError("invalid email address")
    local, domain = v.rsplit("@", 1)
    return f"{local}@{domain.lower()}"


# pydantic's EmailStr rejects special-use domains (.local, .example) used by internal/demo directories.
Email = Annotated[str, AfterValidator(_email)]
