"""Thin MCP client over Streamable HTTP. A fresh session per operation keeps it robust to
MCP server restarts (no stale sessions) at negligible cost for our call volumes."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


@dataclass(frozen=True)
class MCPServer:
    name: str
    url: str


@dataclass(frozen=True)
class MCPToolInfo:
    server: str
    name: str
    description: str
    input_schema: dict[str, Any]


class MCPCallError(RuntimeError):
    pass


async def list_tools(server: MCPServer) -> list[MCPToolInfo]:
    async with streamable_http_client(server.url) as (read, write, _), ClientSession(read, write) as session:
        await session.initialize()
        result = await session.list_tools()
        return [
            MCPToolInfo(server.name, t.name, t.description or "", t.inputSchema or {"type": "object"})
            for t in result.tools
        ]


async def call_tool(server: MCPServer, name: str, arguments: dict[str, Any], timeout_s: float) -> Any:
    async with streamable_http_client(server.url) as (read, write, _), ClientSession(read, write) as session:
        await session.initialize()
        result = await session.call_tool(name, arguments, read_timeout_seconds=timedelta(seconds=timeout_s))
    text = "\n".join(getattr(c, "text", "") for c in result.content if getattr(c, "type", None) == "text")
    if result.isError:
        raise MCPCallError(text or f"MCP tool {name} failed")
    if result.structuredContent is not None:
        sc = result.structuredContent
        # FastMCP wraps non-object return values as {"result": ...}
        return sc.get("result", sc) if isinstance(sc, dict) and set(sc) == {"result"} else sc
    return text
