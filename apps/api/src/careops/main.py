import asyncio
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from typing import Any

import httpx
import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from careops import __version__
from careops.agents import events
from careops.agents.router import router as agents_router
from careops.agents.runner import runner
from careops.agents.tools.registry import configured_mcp_servers, registry
from careops.approvals.router import router as approvals_router
from careops.audit.router import router as audit_router
from careops.auth.router import router as auth_router
from careops.auth.users_router import router as users_router
from careops.core.config import get_settings
from careops.core.db import dispose_engine, get_engine
from careops.core.errors import install_error_handlers, internal_error_response
from careops.core.logging import configure_logging, get_logger
from careops.llm.router import router as llm_router

log = get_logger(__name__)


async def _approval_sweeper() -> None:
    while True:
        await asyncio.sleep(60)
        try:
            n = await runner.expire_stale_approvals()
            if n:
                log.info("approvals.expired", count=n)
        except Exception:
            log.exception("approvals.sweeper_failed")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    configure_logging(s.log_level, json=s.environment != "development")
    await runner.start()
    app.state.mcp_status = await registry.load_mcp(configured_mcp_servers())
    recovered = await runner.recover()
    sweeper = asyncio.create_task(_approval_sweeper())
    log.info("api.started", mcp=app.state.mcp_status, recovered_runs=recovered, version=__version__)
    try:
        yield
    finally:
        sweeper.cancel()
        with suppress(asyncio.CancelledError):
            await sweeper
        await runner.stop()
        await dispose_engine()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title=f"{s.app_name} API",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if s.environment != "production" else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = request_id
        structlog.contextvars.bind_contextvars(request_id=request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            # Answer with the standard envelope instead of re-raising: re-raising makes uvicorn
            # drop the keep-alive connection, breaking the client's next request.
            log.exception("http.unhandled_error", method=request.method, path=request.url.path)
            response = internal_error_response(request_id)
        finally:
            structlog.contextvars.clear_contextvars()
        response.headers["x-request-id"] = request_id
        if not request.url.path.startswith("/health"):
            log.info(
                "http.request",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                duration_ms=round((time.perf_counter() - started) * 1000, 1),
                request_id=request_id,
            )
        return response

    install_error_handlers(app)
    for r in (auth_router, users_router, llm_router, agents_router, approvals_router, audit_router):
        app.include_router(r, prefix="/api/v1")

    @app.get("/health/live", tags=["health"])
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"])
    async def ready(request: Request) -> JSONResponse:
        checks: dict[str, Any] = {}
        try:
            async with get_engine().connect() as conn:
                await conn.execute(text("SELECT 1"))
            checks["postgres"] = "ok"
        except Exception as e:
            checks["postgres"] = f"error: {type(e).__name__}"
        try:
            checks["redis"] = "ok" if await events.ping() else "error"
        except Exception as e:
            checks["redis"] = f"error: {type(e).__name__}"
        try:
            async with httpx.AsyncClient(timeout=3) as c:
                r = await c.get(f"{s.qdrant_url}/readyz")
            checks["qdrant"] = "ok" if r.status_code == 200 else f"error: {r.status_code}"
        except Exception as e:
            checks["qdrant"] = f"error: {type(e).__name__}"
        checks["mcp"] = getattr(request.app.state, "mcp_status", {})
        core_ok = all(checks[k] == "ok" for k in ("postgres", "redis", "qdrant"))
        return JSONResponse(
            {"status": "ok" if core_ok else "degraded", "checks": checks}, status_code=200 if core_ok else 503
        )

    return app


app = create_app()
