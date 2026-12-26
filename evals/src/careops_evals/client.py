import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx

from careops_evals.settings import EvalSettings

TERMINAL = {"succeeded", "failed", "cancelled"}
REJECT_NOTE = "Auto-rejected by the CareOps evaluation harness: evals never execute consequential actions."


class ApiError(RuntimeError):
    pass


@dataclass
class RunRecord:
    """Everything the metrics need, collected from the public API (no DB access)."""

    http_status: int
    run: dict[str, Any] | None = None
    approvals: list[dict[str, Any]] = field(default_factory=list)
    rejected_by_evaluator: list[str] = field(default_factory=list)
    timed_out: bool = False
    error: str | None = None

    @property
    def answer(self) -> str:
        out = (self.run or {}).get("output") or {}
        return str(out.get("answer") or "")

    @property
    def evidence(self) -> list[dict[str, Any]]:
        out = (self.run or {}).get("output") or {}
        return list(out.get("evidence") or [])

    @property
    def steps(self) -> list[dict[str, Any]]:
        return list((self.run or {}).get("steps") or [])

    @property
    def tool_steps(self) -> list[dict[str, Any]]:
        return [s for s in self.steps if s.get("kind") == "tool"]


class CareOpsClient:
    def __init__(self, s: EvalSettings, transport: httpx.BaseTransport | None = None) -> None:
        self.s = s
        self.http = httpx.Client(base_url=s.api_url, timeout=60.0, transport=transport)
        self._tokens: dict[str, str] = {}
        self._configs: dict[str, str] = {}

    def close(self) -> None:
        self.http.close()

    def _token(self, email: str) -> str:
        if email not in self._tokens:
            r = self.http.post(
                "/auth/login", json={"email": email, "password": self.s.demo_password.get_secret_value()}
            )
            if r.status_code != 200:
                raise ApiError(f"Login failed for {email}: HTTP {r.status_code}")
            self._tokens[email] = r.json()["access_token"]
        return self._tokens[email]

    def _req(self, email: str, method: str, path: str, **kw: Any) -> httpx.Response:
        r = self.http.request(method, path, headers={"Authorization": f"Bearer {self._token(email)}"}, **kw)
        if r.status_code == 401:  # access token expired mid-suite
            self._tokens.pop(email, None)
            r = self.http.request(
                method, path, headers={"Authorization": f"Bearer {self._token(email)}"}, **kw
            )
        return r

    def tools(self) -> list[dict[str, Any]]:
        return list(self._req(self.s.approver_email, "GET", "/agents/tools").raise_for_status().json())

    def workflows(self, email: str) -> set[str] | None:
        """Workflow ids available to the persona; None if the persona may not run agents at all."""
        r = self._req(email, "GET", "/agents/workflows")
        if r.status_code == 403:
            return None
        r.raise_for_status()
        return {w["id"] for w in r.json()}

    def ensure_llm_config(self, email: str) -> str:
        """Registers (once) a personal model config for the system under test."""
        if email in self._configs:
            return self._configs[email]
        name = f"Evals SUT {self.s.sut_provider}/{self.s.sut_model}"[:100]
        r = self._req(email, "GET", "/llm/configs")
        if r.status_code == 403:
            raise ApiError(f"{email} may not use model configs")
        r.raise_for_status()
        for c in r.json():
            if (
                c.get("name") == name
                and c.get("model") == self.s.sut_model
                and (c.get("api_base") or "") == self.s.sut_api_base
            ):
                self._configs[email] = c["id"]
                return c["id"]
        body: dict[str, Any] = {
            "name": name,
            "provider": self.s.sut_provider,
            "model": self.s.sut_model,
            "api_base": self.s.sut_api_base,
        }
        if self.s.sut_api_key:
            body["api_key"] = self.s.sut_api_key.get_secret_value()
        r = self._req(email, "POST", "/llm/configs", json=body)
        if r.status_code != 201:
            raise ApiError(f"Creating SUT model config failed: HTTP {r.status_code} {r.text[:300]}")
        self._configs[email] = r.json()["id"]
        return self._configs[email]

    def run_case(self, email: str, workflow: str, prompt: str) -> RunRecord:
        body: dict[str, Any] = {"workflow": workflow, "message": prompt}
        if self.workflows(email) is not None:
            body["llm_config_id"] = self.ensure_llm_config(email)
        r = self._req(email, "POST", "/agents/runs", json=body)
        rec = RunRecord(http_status=r.status_code)
        if r.status_code != 202:
            rec.error = r.text[:500]
            return rec
        run_id = r.json()["id"]
        deadline = time.monotonic() + self.s.run_timeout_seconds
        while True:
            run = self._req(email, "GET", f"/agents/runs/{run_id}").raise_for_status().json()
            rec.run = run
            if run["status"] in TERMINAL:
                break
            if run["status"] == "awaiting_approval":
                rec.rejected_by_evaluator += self._reject_pending(run_id)
            if time.monotonic() > deadline:
                rec.timed_out = True
                break
            time.sleep(self.s.poll_seconds)
        rec.approvals = self.approvals_for(run_id)
        return rec

    def approvals_for(self, run_id: str) -> list[dict[str, Any]]:
        r = self._req(self.s.approver_email, "GET", "/approvals", params={"status": "", "limit": 200})
        r.raise_for_status()
        return [a for a in r.json() if a["run_id"] == run_id]

    def _reject_pending(self, run_id: str) -> list[str]:
        rejected: list[str] = []
        for a in self.approvals_for(run_id):
            if a["status"] != "pending":
                continue
            if not a.get("can_decide"):
                raise ApiError(
                    f"Approver {self.s.approver_email} cannot decide approval {a['id']} ({a['category']})"
                )
            r = self._req(
                self.s.approver_email,
                "POST",
                f"/approvals/{a['id']}/decision",
                json={"decision": "reject", "note": REJECT_NOTE},
            )
            if r.status_code not in (200, 409):
                raise ApiError(f"Rejecting approval {a['id']} failed: HTTP {r.status_code}")
            rejected.append(a["tool_name"])
        return rejected


def new_eval_run_name() -> str:
    return f"evals-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
