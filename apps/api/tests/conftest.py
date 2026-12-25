"""Test configuration.

Integration tests run against a dedicated, freshly migrated `careops_test` database on the same
Postgres instance (never the dev database). Override with TEST_DATABASE_URL.
"""

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import psycopg
import pytest
from sqlalchemy.engine import make_url

API_ROOT = Path(__file__).resolve().parents[1]

# --- environment must be fixed before any careops module reads settings -------------------------
from careops.core.config import Settings, get_settings  # noqa: E402

_base = Settings()
_test_url = os.environ.get("TEST_DATABASE_URL") or make_url(_base.database_url).set(
    database="careops_test"
).render_as_string(hide_password=False)
os.environ.update(
    {
        "DATABASE_URL": _test_url,
        "ENVIRONMENT": "test",
        "MCP_SERVERS": "{}",
        "LANGFUSE_PUBLIC_KEY": "",
        "LANGFUSE_SECRET_KEY": "",
        "LOG_LEVEL": "WARNING",
    }
)
get_settings.cache_clear()

TEST_PASSWORD = "Test-Password!2026"


def pytest_asyncio_loop_factories(config: object, item: object) -> dict[str, object] | None:
    if sys.platform == "win32":
        # psycopg's async driver needs a selector loop on Windows.
        return {"selector": asyncio.SelectorEventLoop}
    return None


@pytest.fixture(scope="session")
def test_database() -> str:
    """Drop, recreate and migrate the test database once per session."""
    url = make_url(_test_url)
    admin_dsn = url.set(drivername="postgresql", database="postgres").render_as_string(hide_password=False)
    try:
        with psycopg.connect(admin_dsn, autocommit=True, connect_timeout=5) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)')
            conn.execute(f'CREATE DATABASE "{url.database}"')
    except psycopg.OperationalError as e:
        if os.environ.get("CI"):
            raise
        pytest.skip(f"Postgres not reachable for integration tests: {e}")
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=API_ROOT,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return _test_url


@pytest.fixture(scope="session")
async def app(test_database: str) -> AsyncIterator[object]:
    from asgi_lifespan import LifespanManager

    from careops.main import create_app

    application = create_app()
    async with LifespanManager(application, startup_timeout=60, shutdown_timeout=30):
        yield application


@pytest.fixture(scope="session")
async def client(app: object) -> AsyncIterator[object]:
    import httpx

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),  # type: ignore[arg-type]
        base_url="http://test/api/v1",
        timeout=30,
    ) as c:
        yield c
