import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from careops.auth.providers import Principal
from careops.rbac.policy import ActionCategory, Permission, Risk


@dataclass(frozen=True)
class Evidence:
    """A citable source an agent used. Surfaced to the user next to the answer."""

    source_type: str  # sql_query | document | ticket | metric | api
    source_id: str
    title: str
    snippet: str | None = None
    uri: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v is not None}


@dataclass
class ToolResult:
    content: Any
    evidence: list[Evidence] = field(default_factory=list)
    is_error: bool = False


@dataclass(frozen=True)
class ToolContext:
    principal: Principal
    run_id: uuid.UUID
    thread_id: str


ToolHandler = Callable[[dict[str, Any], ToolContext], Awaitable[ToolResult]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    permission: Permission
    risk: Risk
    handler: ToolHandler
    category: ActionCategory | None = None
    source: str = "local"  # local | mcp:<server>
    timeout_s: float | None = None
    idempotent: bool = True  # safe to retry automatically on transient failure

    def __post_init__(self) -> None:
        if self.risk != Risk.READ and self.category is None:
            raise ValueError(f"Tool {self.name}: consequential tools must declare an ActionCategory")

    @property
    def requires_approval(self) -> bool:
        return self.risk != Risk.READ

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }
