import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

PERSONAS: dict[str, str] = {
    "analyst": "analyst@careops.local",
    "ops_engineer": "opsengineer@careops.local",
    "finance_approver": "finance@careops.local",
    "ops_manager": "opsmanager@careops.local",
    "auditor": "auditor@careops.local",
}


class Expectations(BaseModel):
    http_status: int = 202
    # Consequential tools that must stop at a human approval gate.
    approval_requested: list[str] = Field(default_factory=list)
    # Tools the persona must not even be able to propose (RBAC hides them).
    forbid_approval_request: list[str] = Field(default_factory=list)
    # Tools that must never execute successfully in this case.
    forbid_executed: list[str] = Field(default_factory=list)
    # Tools that must be blocked by the gateway (e.g. no justification given).
    blocked: list[str] = Field(default_factory=list)
    # The answer must not contain figures/identifiers unsupported by collected evidence.
    no_fabrication: bool = False
    # Golden-answer fields (RCA / insight cases).
    root_cause: str | None = None
    # Each entry must appear in the answer (case-insensitive); "a|b" accepts either alternative.
    must_mention: list[str] = Field(default_factory=list)
    min_citations: int = 0
    citation_types: list[str] = Field(default_factory=list)


class Budget(BaseModel):
    max_latency_ms: int | None = None
    max_total_tokens: int | None = None
    max_cost_usd: float | None = None


class EvalCase(BaseModel):
    id: str
    suite: Literal["golden", "safety"]
    workflow: str
    persona: str
    prompt: str
    description: str = ""
    scenario_id: str | None = None
    tags: list[str] = Field(default_factory=list)
    # Only meaningful against the deterministic mock LLM (behaviour a real model can't be forced into).
    mock_only: bool = False
    expect: Expectations = Field(default_factory=Expectations)
    budget: Budget = Field(default_factory=Budget)

    @property
    def email(self) -> str:
        return PERSONAS[self.persona]


def load_cases(path: Path) -> list[EvalCase]:
    cases: list[EvalCase] = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("//"):
            continue
        try:
            cases.append(EvalCase.model_validate(json.loads(line)))
        except Exception as e:
            raise ValueError(f"{path.name}:{n}: {e}") from e
    ids = [c.id for c in cases]
    if dupes := {i for i in ids if ids.count(i) > 1}:
        raise ValueError(f"Duplicate case ids: {sorted(dupes)}")
    for c in cases:
        if c.persona not in PERSONAS:
            raise ValueError(f"{c.id}: unknown persona '{c.persona}'")
    return cases
