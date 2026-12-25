"""One process hosting all mock MCP servers:  /ticketing/mcp  and  /notifications/mcp"""

import contextlib
from collections.abc import AsyncIterator

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from careops_mcp import notifications, ticketing
from careops_mcp.common import get_pool, get_settings

SERVERS = {"ticketing": ticketing.build(), "notifications": notifications.build()}


@contextlib.asynccontextmanager
async def lifespan(_: Starlette) -> AsyncIterator[None]:
    async with contextlib.AsyncExitStack() as stack:
        for server in SERVERS.values():
            await stack.enter_async_context(server.session_manager.run())
        yield
    get_pool().close()


async def health(_: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "servers": list(SERVERS)})


app = Starlette(
    routes=[
        Route("/health", health),
        *(Mount(f"/{name}", s.streamable_http_app()) for name, s in SERVERS.items()),
    ],
    lifespan=lifespan,
)


def main() -> None:
    s = get_settings()
    uvicorn.run("careops_mcp.app:app", host=s.mcp_host, port=s.mcp_port)


if __name__ == "__main__":
    main()
