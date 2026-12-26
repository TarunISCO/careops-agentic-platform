"""LangGraph agent graph.

    START -> agent --(tool calls?)--> tool_step --(more pending?)--> tool_step ... -> agent -> ... -> END

`tool_step` executes exactly ONE pending tool call per super-step. Every tool result is therefore
checkpointed individually: after a crash or an approval interrupt, execution resumes at the next
un-executed call and completed calls are never repeated.
"""

import json
import operator
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from sqlalchemy import func, select

from careops.agents import events
from careops.agents.gateway import Justifier, execute_tool_call
from careops.agents.tools.base import ToolContext
from careops.agents.tools.registry import registry
from careops.agents.workflows import WorkflowSpec
from careops.auth.providers import Principal
from careops.core.config import get_settings
from careops.core.db import get_sessionmaker
from careops.db.models import AgentRun, AgentStep
from careops.llm import gateway as llm
from careops.llm.gateway import ResolvedModel


class AgentState(TypedDict, total=False):
    messages: Annotated[list[dict[str, Any]], operator.add]
    pending_tool_calls: list[dict[str, Any]]
    evidence: Annotated[list[dict[str, Any]], operator.add]
    steps: int
    final_answer: str | None
    stop_reason: str | None


@dataclass(frozen=True)
class RunContext:
    principal: Principal
    run_id: uuid.UUID
    thread_id: str
    workflow: WorkflowSpec
    models: tuple[ResolvedModel, ...]

    @property
    def tool_ctx(self) -> ToolContext:
        return ToolContext(principal=self.principal, run_id=self.run_id, thread_id=self.thread_id)


def _clean_assistant(msg: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
    if msg.get("tool_calls"):
        out["tool_calls"] = [
            {
                "id": tc.get("id") or uuid.uuid4().hex,
                "type": "function",
                "function": {
                    "name": tc["function"]["name"],
                    "arguments": tc["function"].get("arguments") or "{}",
                },
            }
            for tc in msg["tool_calls"]
        ]
    return out


async def _record_llm_step(ctx: RunContext, result: llm.LLMResult, purpose: str | None = None) -> None:
    async with get_sessionmaker()() as s:
        seq = (
            await s.scalar(
                select(func.coalesce(func.max(AgentStep.seq), 0)).where(AgentStep.run_id == ctx.run_id)
            )
            or 0
        ) + 1
        s.add(
            AgentStep(
                run_id=ctx.run_id,
                seq=seq,
                kind="llm",
                name=result.model,
                agent=ctx.workflow.id,
                status="success",
                input={"purpose": purpose} if purpose else {},
                output={
                    "content": result.content,
                    "tool_calls": [tc["function"]["name"] for tc in result.tool_calls],
                },
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                cost_usd=Decimal(str(result.cost_usd)),
                latency_ms=result.latency_ms,
                attempt=result.attempts,
            )
        )
        run = await s.get(AgentRun, ctx.run_id, with_for_update=True)
        if run is not None:
            run.prompt_tokens += result.prompt_tokens
            run.completion_tokens += result.completion_tokens
            run.cost_usd += Decimal(str(result.cost_usd))
        await s.commit()
    await events.publish(
        ctx.run_id,
        "step",
        {
            "kind": "llm",
            "model": result.model,
            "latency_ms": result.latency_ms,
            "cost_usd": result.cost_usd,
            "tokens": result.prompt_tokens + result.completion_tokens,
            "content": result.content,
        },
    )


def _system_prompt(ctx: RunContext) -> str:
    return ctx.workflow.system_prompt.format(company=get_settings().company_name)


def _justifier(state: AgentState, ctx: RunContext) -> Justifier:
    async def justify(tool: str, args: dict[str, Any]) -> str | None:
        history = state.get("messages", [])
        # Replay up to (excluding) the turn that proposed the call: a dangling assistant
        # message with unanswered tool_calls is rejected by most providers.
        last_call_turn = max(
            (i for i, m in enumerate(history) if m.get("role") == "assistant" and m.get("tool_calls")),
            default=len(history),
        )
        prompt = (
            f"You proposed calling the tool `{tool}` with arguments {json.dumps(args, default=str)}. "
            "A human reviewer must approve it. In 1-3 sentences, state why this action is needed and "
            "which evidence supports it. Reply with the justification only; do not call tools."
        )
        try:
            result = await llm.chat(
                list(ctx.models),
                [
                    {"role": "system", "content": _system_prompt(ctx)},
                    *history[:last_call_turn],
                    {"role": "user", "content": prompt},
                ],
                name=f"justify:{ctx.workflow.id}",
            )
        except llm.LLMError:
            return None
        await _record_llm_step(ctx, result, purpose="rationale")
        return result.content.strip() or None

    return justify


async def agent_node(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    ctx = runtime.context
    steps = state.get("steps", 0)
    if steps >= get_settings().agent_max_steps:
        return {
            "final_answer": "Stopped: step limit reached before a final answer.",
            "stop_reason": "max_steps",
        }

    tools = registry.for_principal(
        ctx.principal.permissions, list(ctx.workflow.tool_names) if ctx.workflow.tool_names else None
    )
    system = _system_prompt(ctx)
    messages = [{"role": "system", "content": system}, *state.get("messages", [])]
    result = await llm.chat(
        list(ctx.models),
        messages,
        tools=[t.openai_schema() for t in tools] or None,
        name=f"agent:{ctx.workflow.id}",
    )
    await _record_llm_step(ctx, result)
    assistant = _clean_assistant(result.message)
    update: dict[str, Any] = {"messages": [assistant], "steps": steps + 1}
    if assistant.get("tool_calls"):
        update["pending_tool_calls"] = assistant["tool_calls"]
    else:
        update["pending_tool_calls"] = []
        update["final_answer"] = assistant["content"]
        update["stop_reason"] = "completed"
    return update


async def tool_step_node(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    ctx = runtime.context
    pending = state.get("pending_tool_calls", [])
    call, rest = pending[0], pending[1:]
    rationale = next(
        (m.get("content") for m in reversed(state.get("messages", [])) if m.get("role") == "assistant"), None
    )
    outcome = await execute_tool_call(
        call,
        ctx.tool_ctx,
        rationale=rationale,
        justify=_justifier(state, ctx),
        evidence_so_far=state.get("evidence", []),
        agent=ctx.workflow.id,
    )
    return {"messages": [outcome.tool_message], "pending_tool_calls": rest, "evidence": outcome.evidence}


def _after_agent(state: AgentState) -> str:
    return "tool_step" if state.get("pending_tool_calls") else END


def _after_tool(state: AgentState) -> str:
    return "tool_step" if state.get("pending_tool_calls") else "agent"


def build_graph() -> StateGraph[AgentState, RunContext, AgentState, AgentState]:
    g = StateGraph(AgentState, context_schema=RunContext)
    g.add_node("agent", agent_node)
    g.add_node("tool_step", tool_step_node)
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", _after_agent, ["tool_step", END])
    g.add_conditional_edges("tool_step", _after_tool, ["tool_step", "agent"])
    return g
