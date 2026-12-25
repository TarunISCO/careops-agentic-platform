"""Tool registry: local tools + tools discovered from MCP servers.

MCP tools are only exposed to agents if they have an entry in `MCP_TOOL_POLICIES`
(deny-by-default): a newly added MCP tool can never silently bypass RBAC or approvals.
"""

from dataclasses import dataclass
from typing import Any

from careops.agents import mcp_client
from careops.agents.mcp_client import MCPServer
from careops.agents.tools.base import Evidence, ToolContext, ToolResult, ToolSpec
from careops.core.config import get_settings
from careops.core.logging import get_logger
from careops.rbac.policy import ActionCategory, Permission, Risk

log = get_logger(__name__)


@dataclass(frozen=True)
class ToolPolicy:
    permission: Permission
    risk: Risk
    category: ActionCategory | None = None
    idempotent: bool = True


MCP_TOOL_POLICIES: dict[str, ToolPolicy] = {
    # ticketing (ServiceNow/Jira-like)
    "ticketing.search_tickets": ToolPolicy(Permission.TICKETS_READ, Risk.READ),
    "ticketing.get_ticket": ToolPolicy(Permission.TICKETS_READ, Risk.READ),
    "ticketing.create_ticket": ToolPolicy(
        Permission.TICKETS_WRITE, Risk.WRITE, ActionCategory.TICKETING, idempotent=False
    ),
    "ticketing.update_ticket": ToolPolicy(Permission.TICKETS_WRITE, Risk.WRITE, ActionCategory.TICKETING),
    # notifications (email via Mailpit)
    "notifications.send_email": ToolPolicy(
        Permission.NOTIFICATIONS_SEND, Risk.WRITE, ActionCategory.NOTIFICATION, idempotent=False
    ),
}


def _tool_name(server: str, tool: str) -> str:
    return f"{server}__{tool}"  # LLM tool names must match ^[a-zA-Z0-9_-]+$


def _to_result(raw: Any) -> ToolResult:
    evidence: list[Evidence] = []
    if isinstance(raw, dict) and isinstance(raw.get("evidence"), list):
        for e in raw["evidence"]:
            try:
                evidence.append(Evidence(**e))
            except TypeError:
                log.warning("mcp.bad_evidence", evidence=e)
        raw = {k: v for k, v in raw.items() if k != "evidence"}
    return ToolResult(content=raw, evidence=evidence)


def _mcp_handler(server: MCPServer, tool: str, timeout_s: float) -> Any:
    async def handler(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        # Propagate the acting identity so the mock system can record who did what.
        payload = {**args, "actor": {"user_id": str(ctx.principal.user_id), "run_id": str(ctx.run_id)}}
        return _to_result(await mcp_client.call_tool(server, tool, payload, timeout_s))

    return handler


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def all(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def for_principal(
        self, permissions: frozenset[Permission], names: list[str] | None = None
    ) -> list[ToolSpec]:
        """Tools a principal may *see*. Execution is re-checked by the gateway regardless."""
        return [
            t
            for t in self._tools.values()
            if t.permission in permissions and (names is None or t.name in names)
        ]

    async def load_mcp(self, servers: list[MCPServer]) -> dict[str, str]:
        """Discover MCP tools; returns per-server status. A down server is not fatal."""
        status: dict[str, str] = {}
        timeout = get_settings().agent_tool_timeout_seconds
        for server in servers:
            try:
                infos = await mcp_client.list_tools(server)
            except Exception as e:
                status[server.name] = f"unavailable: {type(e).__name__}"
                log.warning("mcp.discovery_failed", server=server.name, error=str(e))
                continue
            loaded = 0
            for info in infos:
                policy = MCP_TOOL_POLICIES.get(f"{server.name}.{info.name}")
                if policy is None:
                    log.warning("mcp.tool_without_policy_skipped", server=server.name, tool=info.name)
                    continue
                schema = dict(info.input_schema)
                schema.get("properties", {}).pop("actor", None)
                if "actor" in schema.get("required", []):
                    schema["required"] = [r for r in schema["required"] if r != "actor"]
                self.register(
                    ToolSpec(
                        name=_tool_name(server.name, info.name),
                        description=info.description,
                        parameters=schema,
                        permission=policy.permission,
                        risk=policy.risk,
                        category=policy.category,
                        handler=_mcp_handler(server, info.name, timeout),
                        source=f"mcp:{server.name}",
                        idempotent=policy.idempotent,
                    )
                )
                loaded += 1
            status[server.name] = f"ok ({loaded} tools)"
        return status


registry = ToolRegistry()


def configured_mcp_servers() -> list[MCPServer]:
    return [MCPServer(name, url) for name, url in get_settings().mcp_servers.items()]
