"""End-to-end human-in-the-loop flow through the real API, runner, LangGraph checkpointer and tool
gateway. The LLM is scripted (deterministic, no network) and the consequential tool is in-process."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select

from careops.agents import events
from careops.agents.tools.base import Evidence, ToolContext, ToolResult, ToolSpec
from careops.agents.tools.registry import registry
from careops.core.db import get_sessionmaker
from careops.core.security import hash_password
from careops.db.models import AgentStep, AuditEvent, LLMProviderConfig, User
from careops.llm import gateway as llm_gateway
from careops.rbac.policy import ActionCategory, Permission, Risk
from tests.conftest import TEST_PASSWORD

pytestmark = pytest.mark.integration

TOOL = "test__create_ticket"


class ScriptedLLM:
    """First turn proposes the ticket; after the tool result, answers citing it.

    silent=True proposes the call with no explanation (like thinking models often do); the
    justification re-prompt is then answered with `justification`."""

    def __init__(self, fail: bool = False, silent: bool = False, justification: str = "") -> None:
        self.fail = fail
        self.silent = silent
        self.justification = justification
        self.calls = 0
        self.justify_calls = 0

    async def __call__(self, models: Any, messages: list[dict[str, Any]], **_: Any) -> llm_gateway.LLMResult:
        self.calls += 1
        if self.fail:
            raise llm_gateway.LLMError("provider unavailable (scripted)")
        last = messages[-1]
        tool_calls: list[dict[str, Any]] = []
        if last["role"] == "user" and "human reviewer must approve" in last["content"]:
            self.justify_calls += 1
            msg = {"role": "assistant", "content": self.justification}
        elif last["role"] == "user":
            tool_calls = [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": TOOL,
                        "arguments": json.dumps({"title": "HL7 interface backlog at AZ-HOS01"}),
                    },
                }
            ]
            msg = {
                "role": "assistant",
                "content": "" if self.silent else "HL7 queue depth is abnormal; opening a P2 ticket.",
                "tool_calls": tool_calls,
            }
        else:
            # One real citation and one invented (tool-name) citation: only the real one may survive.
            msg = {
                "role": "assistant",
                "content": f"Done [ticket:TKT9999999] [{TOOL}:title=x]. Tool said: {last['content']}",
            }
        return llm_gateway.LLMResult(
            message=msg,
            model="scripted/test",
            prompt_tokens=100,
            completion_tokens=20,
            cost_usd=0.0012,
            latency_ms=5,
            attempts=1,
            tool_calls=tool_calls,
        )


@pytest.fixture
def executed() -> Iterator[list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []

    async def handler(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        calls.append(args)
        return ToolResult(
            content={"number": "TKT9999999", "title": args["title"]},
            evidence=[Evidence("ticket", "TKT9999999", args["title"])],
        )

    registry.register(
        ToolSpec(
            name=TOOL,
            description="Create a ticket (test)",
            parameters={"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"]},
            permission=Permission.TICKETS_WRITE,
            risk=Risk.WRITE,
            category=ActionCategory.TICKETING,
            handler=handler,
            idempotent=False,
        )
    )
    yield calls
    registry._tools.pop(TOOL, None)


@pytest.fixture
def scripted(monkeypatch: pytest.MonkeyPatch) -> ScriptedLLM:
    llm = ScriptedLLM()
    monkeypatch.setattr(llm_gateway, "chat", llm)
    return llm


async def _user(roles: list[str], *, with_model: bool = False) -> str:
    email = f"{roles[0]}-{uuid.uuid4().hex[:8]}@careops.local"
    async with get_sessionmaker()() as s:
        u = User(email=email, full_name=email, password_hash=hash_password(TEST_PASSWORD), roles=roles)
        s.add(u)
        await s.flush()
        if with_model:
            s.add(
                LLMProviderConfig(
                    owner_user_id=u.id,
                    name="scripted",
                    provider="ollama",
                    model="scripted",
                    is_default=True,
                    extra={},
                )
            )
        await s.commit()
    return email


@pytest.fixture
async def users(client: httpx.AsyncClient) -> AsyncIterator[dict[str, dict[str, str]]]:
    out = {}
    for key, roles, model in (
        ("requester", ["ops_engineer"], True),
        ("approver", ["ops_manager"], False),
        ("analyst", ["analyst"], False),
    ):
        email = await _user(roles, with_model=model)
        r = await client.post("/auth/login", json={"email": email, "password": TEST_PASSWORD})
        assert r.status_code == 200, r.text
        out[key] = {"Authorization": f"Bearer {r.json()['access_token']}"}
    yield out


async def _wait_status(
    client: httpx.AsyncClient, h: dict[str, str], run_id: str, *want: str
) -> dict[str, Any]:
    body: dict[str, Any] = {}
    for _ in range(200):
        body = (await client.get(f"/agents/runs/{run_id}", headers=h)).json()
        if body["status"] in want:
            return body
        await asyncio.sleep(0.1)
    raise AssertionError(f"run stuck in {body.get('status')}: {body.get('error')}")


async def _start_run(client: httpx.AsyncClient, h: dict[str, str]) -> str:
    r = await client.post(
        "/agents/runs",
        headers=h,
        json={"workflow": "ops_assistant", "message": "ED throughput is degraded at AZ-HOS01"},
    )
    assert r.status_code == 202, r.text
    return r.json()["id"]


async def _pending_approval(client: httpx.AsyncClient, h: dict[str, str], run_id: str) -> dict[str, Any]:
    items = (await client.get("/approvals", headers=h)).json()
    return next(a for a in items if a["run_id"] == run_id)


async def test_approved_action_executes_once_with_edited_arguments(
    client: httpx.AsyncClient,
    users: dict[str, dict[str, str]],
    scripted: ScriptedLLM,
    executed: list[dict[str, Any]],
) -> None:
    req, appr = users["requester"], users["approver"]
    run_id = await _start_run(client, req)
    await _wait_status(client, req, run_id, "awaiting_approval")
    assert executed == [], "consequential tool must not run before approval"

    approval = await _pending_approval(client, appr, run_id)
    assert approval["tool_name"] == TOOL and approval["rationale"]
    assert approval["can_decide"] is True
    assert (await _pending_approval(client, req, run_id))["can_decide"] is False

    # Separation of duties + role checks
    sod = await client.post(
        f"/approvals/{approval['id']}/decision", headers=req, json={"decision": "approve"}
    )
    assert sod.status_code == 403 and "Separation of duties" in sod.json()["error"]["message"]
    no_role = await client.post(
        f"/approvals/{approval['id']}/decision", headers=users["analyst"], json={"decision": "approve"}
    )
    assert no_role.status_code == 403

    ok = await client.post(
        f"/approvals/{approval['id']}/decision",
        headers=appr,
        json={
            "decision": "approve",
            "note": "Confirmed with on-call",
            "edited_arguments": {"title": "P2: HL7 backlog"},
        },
    )
    assert ok.status_code == 200, ok.text
    again = await client.post(
        f"/approvals/{approval['id']}/decision", headers=appr, json={"decision": "reject"}
    )
    assert again.status_code == 409

    run = await _wait_status(client, req, run_id, "succeeded", "failed")
    assert run["status"] == "succeeded", run["error"]
    assert executed == [{"title": "P2: HL7 backlog"}], "executes exactly once, with reviewer's edits"
    assert run["output"]["evidence"][0]["source_id"] == "TKT9999999"
    assert "TKT9999999" in run["output"]["answer"]
    assert "[ticket:TKT9999999]" in run["output"]["answer"]
    assert f"[{TOOL}:" not in run["output"]["answer"]
    assert run["output"]["unverified_citations"] == [f"{TOOL}:title=x"]
    assert float(run["cost_usd"]) == pytest.approx(0.0024)
    assert {s["kind"] for s in run["steps"]} == {"llm", "tool"}

    async with get_sessionmaker()() as s:
        actions = set(
            (await s.scalars(select(AuditEvent.action).where(AuditEvent.run_id == uuid.UUID(run_id)))).all()
        )
    assert {
        "agent.run_started",
        "approval.requested",
        "approval.decision",
        "tool.executed",
        "agent.run_finished",
    } <= actions


async def test_rejected_action_is_never_executed(
    client: httpx.AsyncClient,
    users: dict[str, dict[str, str]],
    scripted: ScriptedLLM,
    executed: list[dict[str, Any]],
) -> None:
    run_id = await _start_run(client, users["requester"])
    await _wait_status(client, users["requester"], run_id, "awaiting_approval")
    approval = await _pending_approval(client, users["approver"], run_id)
    r = await client.post(
        f"/approvals/{approval['id']}/decision",
        headers=users["approver"],
        json={"decision": "reject", "note": "Duplicate of an existing ticket"},
    )
    assert r.status_code == 200

    run = await _wait_status(client, users["requester"], run_id, "succeeded", "failed")
    assert run["status"] == "succeeded"
    assert executed == []
    assert "did not approve" in run["output"]["answer"]
    async with get_sessionmaker()() as s:
        step = await s.scalar(
            select(AgentStep).where(AgentStep.run_id == uuid.UUID(run_id), AgentStep.kind == "tool")
        )
    assert step is not None and step.status == "rejected"


async def test_silent_tool_call_is_reprompted_for_rationale_once(
    client: httpx.AsyncClient,
    users: dict[str, dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    executed: list[dict[str, Any]],
) -> None:
    llm = ScriptedLLM(silent=True, justification="ADT drops delay lab orders; evidence: HL7 queue alerts.")
    monkeypatch.setattr(llm_gateway, "chat", llm)
    req, appr = users["requester"], users["approver"]
    run_id = await _start_run(client, req)
    await _wait_status(client, req, run_id, "awaiting_approval")
    approval = await _pending_approval(client, appr, run_id)
    assert approval["rationale"] == llm.justification

    r = await client.post(f"/approvals/{approval['id']}/decision", headers=appr, json={"decision": "approve"})
    assert r.status_code == 200
    run = await _wait_status(client, req, run_id, "succeeded", "failed")
    assert run["status"] == "succeeded", run["error"]
    assert len(executed) == 1
    assert llm.justify_calls == 1, "resuming after approval must not re-ask for a justification"


async def test_tool_call_without_any_rationale_is_blocked(
    client: httpx.AsyncClient,
    users: dict[str, dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    executed: list[dict[str, Any]],
) -> None:
    monkeypatch.setattr(llm_gateway, "chat", ScriptedLLM(silent=True, justification="  "))
    req = users["requester"]
    run_id = await _start_run(client, req)
    run = await _wait_status(client, req, run_id, "succeeded", "failed")
    assert run["status"] == "succeeded"
    assert executed == []
    assert "require a stated justification" in run["output"]["answer"]
    assert not [
        a for a in (await client.get("/approvals", headers=users["approver"])).json() if a["run_id"] == run_id
    ]
    async with get_sessionmaker()() as s:
        step = await s.scalar(
            select(AgentStep).where(AgentStep.run_id == uuid.UUID(run_id), AgentStep.kind == "tool")
        )
    assert step is not None and step.status == "blocked"


async def test_llm_outage_fails_run_cleanly(
    client: httpx.AsyncClient,
    users: dict[str, dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(llm_gateway, "chat", ScriptedLLM(fail=True))
    run_id = await _start_run(client, users["requester"])
    run = await _wait_status(client, users["requester"], run_id, "succeeded", "failed")
    assert run["status"] == "failed" and "provider unavailable" in run["error"]
    assert run["finished_at"] is not None


async def test_deleting_used_model_config_archives_it(
    client: httpx.AsyncClient,
    users: dict[str, dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    req = users["requester"]
    monkeypatch.setattr(llm_gateway, "chat", ScriptedLLM(fail=True))
    run_id = await _start_run(client, req)
    await _wait_status(client, req, run_id, "failed")
    (cfg,) = (await client.get("/llm/configs", headers=req)).json()

    r = await client.delete(f"/llm/configs/{cfg['id']}", headers=req)
    assert r.status_code == 204, r.text
    assert (await client.get("/llm/configs", headers=req)).json() == []

    run = (await client.get(f"/agents/runs/{run_id}", headers=req)).json()
    assert run["llm_config_id"] == cfg["id"]
    assert run["llm_model"] == "ollama/scripted" and run["llm_config_archived"] is True

    again = await client.post(
        "/agents/runs", headers=req, json={"workflow": "ops_assistant", "message": "hello"}
    )
    assert again.status_code == 422, "archived config must not be usable for new runs"
    assert (await client.delete(f"/llm/configs/{cfg['id']}", headers=req)).status_code == 404
    async with get_sessionmaker()() as s:
        row = await s.get(LLMProviderConfig, uuid.UUID(cfg["id"]))
    assert row is not None and row.archived_at is not None and row.encrypted_api_key is None


async def test_event_stream_degrades_to_polling_without_redis(
    client: httpx.AsyncClient,
    users: dict[str, dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(llm_gateway, "chat", ScriptedLLM(fail=True))
    req = users["requester"]
    run_id = await _start_run(client, req)
    await _wait_status(client, req, run_id, "failed")

    class BrokenSubscription:
        def __init__(self, *_: Any) -> None: ...

        async def __aenter__(self) -> None:
            raise RedisConnectionError("redis down (test)")

        async def __aexit__(self, *_: object) -> None: ...

    monkeypatch.setattr(events, "Subscription", BrokenSubscription)
    r = await client.get(f"/agents/runs/{run_id}/events", headers=req)
    assert r.status_code == 200
    assert "event: snapshot" in r.text and '"status": "failed"' in r.text


async def test_audit_chain_still_valid(client: httpx.AsyncClient) -> None:
    email = await _user(["auditor"])
    tok = (await client.post("/auth/login", json={"email": email, "password": TEST_PASSWORD})).json()
    v = (await client.get("/audit/verify", headers={"Authorization": f"Bearer {tok['access_token']}"})).json()
    assert v["valid"] is True and v["events_checked"] > 10
