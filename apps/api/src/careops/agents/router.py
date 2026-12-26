import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from redis.exceptions import RedisError
from sqlalchemy import select

from careops.agents import events
from careops.agents.runner import runner
from careops.agents.tools.registry import registry
from careops.agents.workflows import WORKFLOWS
from careops.auth.deps import SessionDep, require
from careops.auth.providers import Principal
from careops.core.db import get_sessionmaker
from careops.core.errors import NotFound
from careops.core.logging import get_logger
from careops.db.models import AgentRun, AgentStep, LLMProviderConfig
from careops.rbac.policy import Permission, has_permission

log = get_logger(__name__)

router = APIRouter(prefix="/agents", tags=["agents"])
RunAgents = Annotated[Principal, Depends(require(Permission.AGENTS_RUN))]

TERMINAL = {"succeeded", "failed", "cancelled"}
POLL_FALLBACK_S = 2.0


class WorkflowOut(BaseModel):
    id: str
    name: str
    description: str


class ToolOut(BaseModel):
    name: str
    description: str
    source: str
    risk: str
    category: str | None
    requires_approval: bool
    permitted: bool


class RunIn(BaseModel):
    workflow: str = "ops_assistant"
    message: str = Field(min_length=1, max_length=8000)
    llm_config_id: uuid.UUID | None = None


class StepOut(BaseModel):
    seq: int
    kind: str
    name: str
    agent: str | None
    status: str
    input: dict[str, Any]
    output: dict[str, Any] | None
    error: str | None
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal
    latency_ms: int | None
    attempt: int
    created_at: datetime

    model_config = {"from_attributes": True}


class RunOut(BaseModel):
    id: uuid.UUID
    workflow: str
    status: str
    input: dict[str, Any]
    output: dict[str, Any] | None
    error: str | None
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal
    latency_ms: int | None
    trace_id: str | None
    created_at: datetime
    finished_at: datetime | None

    model_config = {"from_attributes": True}


class RunDetail(RunOut):
    steps: list[StepOut]
    llm_config_id: uuid.UUID | None = None
    llm_model: str | None = None  # "provider/model", resolved even if the config was archived
    llm_config_archived: bool = False


async def _owned_run(session: SessionDep, principal: Principal, run_id: uuid.UUID) -> AgentRun:
    run = await session.get(AgentRun, run_id)
    # Auditors/admins may inspect any run; others only their own.
    if run is None or (run.user_id != principal.user_id and not principal.has(Permission.AUDIT_READ)):
        raise NotFound("Run not found")
    return run


@router.get("/workflows", response_model=list[WorkflowOut])
async def list_workflows(principal: RunAgents) -> list[WorkflowOut]:
    return [
        WorkflowOut(id=w.id, name=w.name, description=w.description)
        for w in WORKFLOWS.values()
        if principal.has(w.required_permission)
    ]


@router.get("/tools", response_model=list[ToolOut])
async def list_tools(principal: RunAgents) -> list[ToolOut]:
    return [
        ToolOut(
            name=t.name,
            description=t.description,
            source=t.source,
            risk=t.risk,
            category=t.category,
            requires_approval=t.requires_approval,
            permitted=has_permission(list(principal.roles), t.permission),
        )
        for t in registry.all()
    ]


@router.post("/runs", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def create_run(body: RunIn, principal: RunAgents) -> RunOut:
    run = await runner.create_run(principal, body.workflow, body.message, body.llm_config_id)
    return RunOut.model_validate(run)


@router.get("/runs", response_model=list[RunOut])
async def list_runs(
    principal: RunAgents, session: SessionDep, limit: int = Query(default=50, le=200)
) -> list[RunOut]:
    q = select(AgentRun).order_by(AgentRun.created_at.desc()).limit(limit)
    if not principal.has(Permission.AUDIT_READ):
        q = q.where(AgentRun.user_id == principal.user_id)
    return [RunOut.model_validate(r) for r in (await session.scalars(q)).all()]


@router.get("/runs/{run_id}", response_model=RunDetail)
async def get_run(run_id: uuid.UUID, principal: RunAgents, session: SessionDep) -> RunDetail:
    run = await _owned_run(session, principal, run_id)
    steps = (
        await session.scalars(select(AgentStep).where(AgentStep.run_id == run_id).order_by(AgentStep.seq))
    ).all()
    cfg = await session.get(LLMProviderConfig, run.llm_config_id) if run.llm_config_id else None
    return RunDetail(
        **RunOut.model_validate(run).model_dump(),
        steps=[StepOut.model_validate(s) for s in steps],
        llm_config_id=run.llm_config_id,
        llm_model=f"{cfg.provider}/{cfg.model}" if cfg else None,
        llm_config_archived=bool(cfg and cfg.archived_at),
    )


@router.get("/runs/{run_id}/events")
async def stream_run(run_id: uuid.UUID, principal: RunAgents, session: SessionDep) -> StreamingResponse:
    await _owned_run(session, principal, run_id)  # authorize before streaming

    async def current() -> dict[str, Any]:
        async with get_sessionmaker()() as s:
            run = await s.get(AgentRun, run_id)
            assert run is not None
            return RunOut.model_validate(run).model_dump(mode="json")

    async def live() -> AsyncIterator[str]:
        async with events.Subscription(run_id) as sub:
            snapshot = await current()
            yield f"event: snapshot\ndata: {json.dumps(snapshot)}\n\n"
            if snapshot["status"] in TERMINAL:
                return
            while True:
                evt = await sub.next(wait_s=15)
                if evt is None:
                    # Quiet period: re-check the source of truth in case a publish was lost.
                    snapshot = await current()
                    if snapshot["status"] in TERMINAL:
                        yield f"event: snapshot\ndata: {json.dumps(snapshot)}\n\n"
                        return
                    yield ": keepalive\n\n"
                    continue
                yield f"event: {evt['event']}\ndata: {json.dumps(evt)}\n\n"
                if evt["event"] == "run.status" and evt["data"].get("status") in TERMINAL:
                    return

    async def polled() -> AsyncIterator[str]:
        last: dict[str, Any] | None = None
        while True:
            snapshot = await current()
            if snapshot != last:
                yield f"event: snapshot\ndata: {json.dumps(snapshot)}\n\n"
                last = snapshot
            else:
                yield ": keepalive\n\n"
            if snapshot["status"] in TERMINAL:
                return
            await asyncio.sleep(POLL_FALLBACK_S)

    async def gen() -> AsyncIterator[str]:
        try:
            async for chunk in live():
                yield chunk
        except (RedisError, OSError) as e:
            # The event bus is an accelerator; Postgres is the source of truth, so degrade to polling.
            log.warning("events.stream_degraded", run_id=str(run_id), error=f"{type(e).__name__}: {e}")
            async for chunk in polled():
                yield chunk

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
