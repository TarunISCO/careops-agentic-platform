"""Agent run orchestration: lifecycle, checkpointing, approval resume and crash recovery."""

import asyncio
import uuid
import zlib
from datetime import UTC, datetime
from typing import Any, cast

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import select

from careops.agents import events
from careops.agents.citations import verify_citations
from careops.agents.graph import RunContext, build_graph
from careops.agents.workflows import WORKFLOWS
from careops.audit import service as audit
from careops.auth.providers import Principal
from careops.core.config import get_settings
from careops.core.db import get_sessionmaker
from careops.core.errors import NotFound, PermissionDenied
from careops.core.logging import get_logger
from careops.core.tracing import current_trace_id, flush, observation, trace_attributes
from careops.db.models import AgentRun, ApprovalRequest, User
from careops.llm.service import resolve_models

log = get_logger(__name__)

ACTIVE_STATUSES = ("queued", "running")


class NoModelConfigured(PermissionDenied):
    status_code = 422
    code = "no_model_configured"


class AgentRunner:
    def __init__(self) -> None:
        self._pool: AsyncConnectionPool | None = None
        self._graph: Any = None
        self._tasks: set[asyncio.Task[None]] = set()

    async def start(self) -> None:
        self._pool = AsyncConnectionPool(
            get_settings().psycopg_dsn,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
            min_size=2,
            max_size=20,
            open=False,
        )
        await self._pool.open(wait=True)
        saver = AsyncPostgresSaver(self._pool)  # type: ignore[arg-type]
        await saver.setup()
        self._graph = build_graph().compile(checkpointer=saver)

    async def stop(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._pool is not None:
            await self._pool.close()
        flush()

    @property
    def graph(self) -> Any:
        if self._graph is None:
            raise RuntimeError("AgentRunner not started")
        return self._graph

    def _spawn(self, coro: Any) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ------------------------------------------------------------------ public API
    async def create_run(
        self, principal: Principal, workflow_id: str, message: str, llm_config_id: uuid.UUID | None
    ) -> AgentRun:
        wf = WORKFLOWS.get(workflow_id)
        if wf is None:
            raise NotFound(f"Unknown workflow '{workflow_id}'")
        if not principal.has(wf.required_permission):
            raise PermissionDenied(f"Missing permission: {wf.required_permission}")
        async with get_sessionmaker()() as s:
            models = await resolve_models(s, principal.user_id, llm_config_id)
            if not models:
                raise NoModelConfigured("No LLM configured. Add a model in Settings → Models first.")
            run_id = uuid.uuid4()
            run = AgentRun(
                id=run_id,
                thread_id=str(run_id),
                workflow=workflow_id,
                user_id=principal.user_id,
                llm_config_id=uuid.UUID(models[0].config_id) if models[0].config_id else None,
                status="queued",
                input={"message": message},
            )
            s.add(run)
            await s.flush()
            await audit.record(
                s,
                actor_type="user",
                actor_id=str(principal.user_id),
                action="agent.run_started",
                resource_type="agent_run",
                resource_id=str(run_id),
                run_id=run_id,
                details={"workflow": workflow_id, "model": models[0].litellm_model},
            )
            await s.commit()
        self._spawn(self._execute(run_id, {"messages": [{"role": "user", "content": message}]}))
        return run

    def resume(self, run_id: uuid.UUID, approval_id: uuid.UUID) -> None:
        self._spawn(self._execute(run_id, Command(resume={"approval_id": str(approval_id)})))

    async def recover(self) -> int:
        """Resume runs interrupted by a crash/restart from their last checkpoint."""
        async with get_sessionmaker()() as s:
            runs = (await s.scalars(select(AgentRun).where(AgentRun.status.in_(ACTIVE_STATUSES)))).all()
        for run in runs:
            config = {"configurable": {"thread_id": run.thread_id}}
            snapshot = await self.graph.aget_state(config)
            graph_input: Any = (
                None
                if snapshot.values
                else {"messages": [{"role": "user", "content": run.input.get("message", "")}]}
            )
            log.info("agent.recovering_run", run_id=str(run.id), from_checkpoint=bool(snapshot.values))
            self._spawn(self._execute(run.id, graph_input, recovered=True))
        return len(runs)

    async def expire_stale_approvals(self) -> int:
        now = datetime.now(UTC)
        async with get_sessionmaker()() as s:
            stale = (
                await s.scalars(
                    select(ApprovalRequest).where(
                        ApprovalRequest.status == "pending", ApprovalRequest.expires_at < now
                    )
                )
            ).all()
            for a in stale:
                a.status = "expired"
                a.decided_at = now
                await audit.record(
                    s,
                    actor_type="system",
                    actor_id="approval-sweeper",
                    action="approval.expired",
                    resource_type="approval",
                    resource_id=str(a.id),
                    run_id=a.run_id,
                )
            await s.commit()
        for a in stale:
            self.resume(a.run_id, a.id)
        return len(stale)

    # ------------------------------------------------------------------ execution
    async def _execute(self, run_id: uuid.UUID, graph_input: Any, recovered: bool = False) -> None:
        assert self._pool is not None
        lock_key = zlib.crc32(run_id.bytes)
        # Session-level advisory lock: guarantees a run executes on at most one worker/replica.
        async with self._pool.connection() as lock_conn:
            got = cast(
                "dict[str, Any] | None",
                await (
                    await lock_conn.execute("SELECT pg_try_advisory_lock(%s) AS ok", (lock_key,))
                ).fetchone(),
            )
            if not got or not got["ok"]:
                log.info("agent.run_locked_elsewhere", run_id=str(run_id))
                return
            try:
                await self._execute_locked(run_id, graph_input, recovered)
            finally:
                await lock_conn.execute("SELECT pg_advisory_unlock(%s)", (lock_key,))

    async def _execute_locked(self, run_id: uuid.UUID, graph_input: Any, recovered: bool) -> None:
        async with get_sessionmaker()() as s:
            run = await s.get(AgentRun, run_id)
            if run is None:
                return
            user = await s.get(User, run.user_id)
            if user is None or not user.is_active:
                run.status, run.error = "failed", "Run owner is inactive"
                await s.commit()
                return
            principal = Principal.from_user(user)
            models = await resolve_models(s, user.id, run.llm_config_id)
            run.status = "running"
            await s.commit()
            workflow_id, thread_id, created_at = run.workflow, run.thread_id, run.created_at

        await events.publish(run_id, "run.status", {"status": "running", "recovered": recovered})
        ctx = RunContext(principal, run_id, thread_id, WORKFLOWS[workflow_id], tuple(models))
        config = {"configurable": {"thread_id": thread_id}}
        status, output, error, trace_id = "failed", None, None, None
        try:
            with (
                trace_attributes(
                    user_id=str(principal.user_id), session_id=thread_id, tags=[workflow_id], run_id=run_id
                ),
                observation(
                    f"run:{workflow_id}",
                    as_type="agent",
                    trace_seed=str(run_id),
                    input=graph_input if isinstance(graph_input, dict) else None,
                    metadata={"segment": "start" if isinstance(graph_input, dict) else "resume"},
                ) as root,
            ):
                trace_id = current_trace_id()
                await self.graph.ainvoke(graph_input, config, context=ctx, durability="sync")
                snapshot = await self.graph.aget_state(config)
                if snapshot.interrupts:
                    status = "awaiting_approval"
                else:
                    values = snapshot.values
                    status = "succeeded"
                    evidence = values.get("evidence", [])
                    answer, unverified = verify_citations(values.get("final_answer") or "", evidence)
                    if unverified:
                        log.warning(
                            "agent.unverified_citations_removed", run_id=str(run_id), citations=unverified
                        )
                    output = {
                        "answer": answer,
                        "stop_reason": values.get("stop_reason"),
                        "evidence": evidence,
                        "unverified_citations": unverified,
                    }
                    root.update(output=output)
        except asyncio.CancelledError:
            # Shutdown: leave status "running" so `recover()` resumes it on next start.
            log.warning("agent.run_cancelled_for_shutdown", run_id=str(run_id))
            raise
        except Exception as e:
            error = f"{type(e).__name__}: {e}"[:2000]
            log.exception("agent.run_failed", run_id=str(run_id))

        async with get_sessionmaker()() as s:
            run = await s.get(AgentRun, run_id)
            assert run is not None
            run.status, run.output, run.error = status, output, error
            run.trace_id = trace_id or run.trace_id
            if status in ("succeeded", "failed"):
                run.finished_at = datetime.now(UTC)
                run.latency_ms = int((run.finished_at - created_at).total_seconds() * 1000)
                await audit.record(
                    s,
                    actor_type="agent",
                    actor_id=f"run:{run_id}",
                    action="agent.run_finished",
                    outcome="success" if status == "succeeded" else "failure",
                    resource_type="agent_run",
                    resource_id=str(run_id),
                    run_id=run_id,
                    details={
                        "status": status,
                        "cost_usd": str(run.cost_usd),
                        "error": error,
                        "unverified_citations_removed": len((output or {}).get("unverified_citations", [])),
                    },
                )
            await s.commit()
        await events.publish(run_id, "run.status", {"status": status, "output": output, "error": error})


runner = AgentRunner()
