"""Tool gateway: the single choke point every agent tool call passes through.

Order of enforcement for each call:
  1. resolve tool (unknown => error back to the model)
  2. RBAC: principal must hold the tool's permission (denials are audited)
  3. consequential tools => a stated rationale is mandatory (one re-prompt via `justify`, else the
     call is blocked), then a persisted ApprovalRequest + LangGraph interrupt (human-in-the-loop);
     after resume, the decision is re-read from the DB (never trusted from the resume payload)
  4. execution with timeout + bounded retries (retries only for idempotent tools)
  5. PHI redaction of output before it reaches the LLM (data minimisation)
  6. AgentStep + hash-chained audit event + Langfuse tool span

NOTE: LangGraph re-executes a node from its start when resumed after `interrupt()`. Everything
before the interrupt here is idempotent (approval lookup-or-create keyed by tool_call_id; the
justification re-prompt only runs while no approval exists yet).
"""

import asyncio
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from langgraph.types import interrupt
from sqlalchemy import func, select

from careops.agents import events
from careops.agents.tools.base import ToolContext, ToolResult, ToolSpec
from careops.agents.tools.registry import registry
from careops.audit import service as audit
from careops.core.config import get_settings
from careops.core.db import get_sessionmaker
from careops.core.logging import get_logger
from careops.core.tracing import observation
from careops.db.models import AgentRun, AgentStep, ApprovalRequest
from careops.phi.masking import redact_text

log = get_logger(__name__)

MAX_TOOL_OUTPUT_CHARS = 12_000
_TRANSIENT = (TimeoutError, ConnectionError, httpx.TransportError)

# Asks the model why it wants to run (tool_name, arguments); returns the justification text.
Justifier = Callable[[str, dict[str, Any]], Awaitable[str | None]]


@dataclass
class GatewayOutcome:
    tool_message: dict[str, Any]
    evidence: list[dict[str, Any]] = field(default_factory=list)
    status: str = "success"  # success | error | denied | blocked | rejected


def _tool_message(call_id: str, content: Any) -> dict[str, Any]:
    text = content if isinstance(content, str) else json.dumps(content, default=str)
    if len(text) > MAX_TOOL_OUTPUT_CHARS:
        text = text[:MAX_TOOL_OUTPUT_CHARS] + "\n…[truncated]"
    return {"role": "tool", "tool_call_id": call_id, "content": text}


async def _record_step(
    ctx: ToolContext,
    *,
    name: str,
    status: str,
    args: dict[str, Any],
    output: Any = None,
    error: str | None = None,
    latency_ms: int | None = None,
    attempt: int = 1,
    agent: str | None = None,
) -> None:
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
                kind="tool",
                name=name,
                agent=agent,
                status=status,
                input=args,
                output={"result": output} if output is not None else None,
                error=error,
                latency_ms=latency_ms,
                attempt=attempt,
            )
        )
        await s.commit()
    await events.publish(
        ctx.run_id, "step", {"kind": "tool", "name": name, "status": status, "latency_ms": latency_ms}
    )


async def _audit(
    ctx: ToolContext, action: str, outcome: str, spec_name: str, details: dict[str, Any]
) -> None:
    async with get_sessionmaker()() as s:
        await audit.record(
            s,
            actor_type="agent",
            actor_id=f"run:{ctx.run_id}",
            action=action,
            outcome=outcome,  # type: ignore[arg-type]
            resource_type="tool",
            resource_id=spec_name,
            run_id=ctx.run_id,
            details={"on_behalf_of": str(ctx.principal.user_id), **details},
        )
        await s.commit()


async def _find_approval(s: Any, run_id: uuid.UUID, call_id: str) -> ApprovalRequest | None:
    return await s.scalar(
        select(ApprovalRequest).where(
            ApprovalRequest.run_id == run_id, ApprovalRequest.tool_call_id == call_id
        )
    )


async def _ensure_approval(
    ctx: ToolContext,
    spec: ToolSpec,
    call_id: str,
    args: dict[str, Any],
    rationale: str | None,
    evidence: list[dict[str, Any]],
) -> ApprovalRequest:
    async with get_sessionmaker()() as s:
        existing = await _find_approval(s, ctx.run_id, call_id)
        if existing is not None:
            return existing
        assert spec.category is not None
        approval = ApprovalRequest(
            run_id=ctx.run_id,
            thread_id=ctx.thread_id,
            tool_call_id=call_id,
            tool_name=spec.name,
            category=spec.category.value,
            risk=spec.risk.value,
            arguments=args,
            rationale=rationale,
            evidence=evidence,
            requested_by=ctx.principal.user_id,
            expires_at=datetime.now(UTC) + timedelta(hours=get_settings().approval_ttl_hours),
        )
        s.add(approval)
        run = await s.get(AgentRun, ctx.run_id)
        if run is not None:
            run.status = "awaiting_approval"
        await s.flush()
        await audit.record(
            s,
            actor_type="agent",
            actor_id=f"run:{ctx.run_id}",
            action="approval.requested",
            outcome="pending",
            resource_type="approval",
            resource_id=str(approval.id),
            run_id=ctx.run_id,
            details={"tool": spec.name, "category": spec.category.value, "risk": spec.risk.value},
        )
        await s.commit()
    await events.publish(
        ctx.run_id,
        "approval.requested",
        {
            "approval_id": str(approval.id),
            "tool": spec.name,
            "category": spec.category.value,
            "arguments": args,
        },
    )
    return approval


async def _invoke_with_retries(
    spec: ToolSpec, args: dict[str, Any], ctx: ToolContext
) -> tuple[ToolResult, int]:
    s = get_settings()
    timeout = spec.timeout_s or s.agent_tool_timeout_seconds
    max_attempts = 1 + (s.agent_max_tool_retries if spec.idempotent else 0)
    for attempt in range(1, max_attempts + 1):
        try:
            return await asyncio.wait_for(spec.handler(args, ctx), timeout=timeout), attempt
        except _TRANSIENT as e:
            if attempt == max_attempts:
                raise
            log.warning("tool.transient_retry", tool=spec.name, attempt=attempt, error=str(e))
            await asyncio.sleep(min(4.0, 0.5 * 2 ** (attempt - 1)))
    raise AssertionError("unreachable")


async def execute_tool_call(
    call: dict[str, Any],
    ctx: ToolContext,
    *,
    rationale: str | None = None,
    justify: Justifier | None = None,
    evidence_so_far: list[dict[str, Any]] | None = None,
    agent: str | None = None,
) -> GatewayOutcome:
    call_id: str = call.get("id") or uuid.uuid4().hex
    name: str = call.get("function", {}).get("name", "")
    raw_args = call.get("function", {}).get("arguments") or "{}"
    try:
        args: dict[str, Any] = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
    except json.JSONDecodeError:
        return GatewayOutcome(
            _tool_message(call_id, {"error": "Arguments were not valid JSON."}), status="error"
        )

    spec = registry.get(name)
    if spec is None:
        return GatewayOutcome(_tool_message(call_id, {"error": f"Unknown tool '{name}'."}), status="error")

    if not ctx.principal.has(spec.permission):
        await _audit(ctx, "tool.denied", "denied", name, {"permission": spec.permission, "arguments": args})
        await _record_step(ctx, name=name, status="denied", args=args, error="permission denied", agent=agent)
        return GatewayOutcome(
            _tool_message(call_id, {"error": f"Permission denied: the user lacks '{spec.permission}'."}),
            status="denied",
        )

    if spec.requires_approval:
        async with get_sessionmaker()() as s:
            existing = await _find_approval(s, ctx.run_id, call_id)
        if existing is None and not (rationale or "").strip():
            rationale = await justify(name, args) if justify else None
            if not (rationale or "").strip():
                await _audit(
                    ctx, "tool.blocked", "denied", name, {"reason": "no_rationale", "arguments": args}
                )
                await _record_step(
                    ctx, name=name, status="blocked", args=args, error="no rationale provided", agent=agent
                )
                return GatewayOutcome(
                    _tool_message(
                        call_id,
                        {
                            "error": "Blocked: consequential actions require a stated justification. "
                            "Explain why the action is needed and which evidence supports it."
                        },
                    ),
                    status="blocked",
                )
        approval = await _ensure_approval(ctx, spec, call_id, args, rationale, (evidence_so_far or [])[-10:])
        interrupt(
            {
                "type": "approval_required",
                "approval_id": str(approval.id),
                "tool": name,
                "category": approval.category,
                "arguments": args,
            }
        )
        # Resumed: trust only the persisted decision.
        async with get_sessionmaker()() as s:
            decided = await s.get(ApprovalRequest, approval.id)
        if decided is None or decided.status != "approved":
            status = decided.status if decided else "missing"
            note = decided.decision_note if decided else None
            await _record_step(
                ctx, name=name, status="rejected", args=args, error=f"approval {status}", agent=agent
            )
            return GatewayOutcome(
                _tool_message(
                    call_id,
                    {
                        "error": f"A human reviewer did not approve this action (status: {status}).",
                        "reviewer_note": note,
                    },
                ),
                status="rejected",
            )
        args = decided.edited_arguments or args

    started = time.perf_counter()
    with observation(f"tool:{name}", as_type="tool", input=args, metadata={"source": spec.source}) as span:
        try:
            result, attempts = await _invoke_with_retries(spec, args, ctx)
        except Exception as e:
            latency = int((time.perf_counter() - started) * 1000)
            err = f"{type(e).__name__}: {e}"[:1000]
            span.update(level="ERROR", status_message=err)
            await _record_step(
                ctx, name=name, status="error", args=args, error=err, latency_ms=latency, agent=agent
            )
            await _audit(
                ctx, "tool.executed", "failure", name, {"error": err, "consequential": spec.requires_approval}
            )
            return GatewayOutcome(_tool_message(call_id, {"error": f"Tool failed: {err}"}), status="error")

        latency = int((time.perf_counter() - started) * 1000)
        content = result.content
        redactions: dict[str, int] = {}
        if get_settings().phi_redact_llm_context:
            text = content if isinstance(content, str) else json.dumps(content, default=str)
            text, redactions = redact_text(text)
            content = text
        span.update(output=content, metadata={"attempts": attempts, "phi_redactions": redactions})

    evidence = [e.to_dict() for e in result.evidence]
    await _record_step(
        ctx,
        name=name,
        status="error" if result.is_error else "success",
        args=args,
        output=content,
        latency_ms=latency,
        attempt=attempts,
        agent=agent,
    )
    await _audit(
        ctx,
        "tool.executed",
        "failure" if result.is_error else "success",
        name,
        {
            "consequential": spec.requires_approval,
            "attempts": attempts,
            "phi_redactions": redactions,
            "evidence_ids": [e["source_id"] for e in evidence],
        },
    )
    return GatewayOutcome(
        _tool_message(call_id, content), evidence=evidence, status="error" if result.is_error else "success"
    )
