import time
from dataclasses import dataclass, field
from typing import Any

from deepeval.metrics import BaseMetric
from deepeval.test_case import LLMTestCase

from careops_evals.client import CareOpsClient, RunRecord
from careops_evals.dataset import EvalCase
from careops_evals.judge import build_judge
from careops_evals.metrics import (
    BudgetMetric,
    CitationMetric,
    MustMentionMetric,
    NoFabricationMetric,
    SafetyMetric,
    evidence_context,
    faithfulness_metric,
    groundedness_metric,
    root_cause_metric,
)
from careops_evals.pacing import pacer
from careops_evals.settings import EvalSettings


@dataclass
class MetricResult:
    name: str
    score: float | None
    threshold: float
    success: bool
    reason: str | None
    judged: bool = False
    error: str | None = None


@dataclass
class CaseResult:
    case: EvalCase
    status: str  # passed | failed | skipped | error
    reason: str | None = None
    record: RunRecord | None = None
    metrics: list[MetricResult] = field(default_factory=list)
    started_at: float = field(default_factory=time.time)


def _log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _skip_reason(case: EvalCase, available: set[str] | None, mock: bool) -> str | None:
    if case.mock_only and not mock:
        return "mock-only case (needs the deterministic mock LLM)"
    if case.expect.http_status == 202 and available is not None and case.workflow not in available:
        return f"workflow '{case.workflow}' is not available yet"
    return None


def _measure(metric: BaseMetric, tc: LLMTestCase, *, judged: bool) -> MetricResult:
    name = str(getattr(metric, "__name__", type(metric).__name__))
    threshold = float(metric.threshold or 0)
    try:
        metric.measure(tc)
        score = float(metric.score) if metric.score is not None else None
        return MetricResult(name, score, threshold, bool(metric.is_successful()), metric.reason, judged)
    except Exception as e:  # a judge outage must not hide the deterministic results
        return MetricResult(name, None, threshold, False, None, judged, f"{type(e).__name__}: {e}"[:500])


def run_cases(
    s: EvalSettings, cases: list[EvalCase], *, judge: bool, mock: bool, client: CareOpsClient | None = None
) -> list[CaseResult]:
    own_client = client is None
    api = client or CareOpsClient(s)
    judge_model = build_judge(s) if judge else None
    results: list[CaseResult] = []
    try:
        tools = api.tools()
        ctx = {"consequential_tools": {t["name"] for t in tools if t["requires_approval"]}}
        availability: dict[str, set[str] | None] = {}
        for i, case in enumerate(cases, start=1):
            if case.email not in availability:
                availability[case.email] = api.workflows(case.email)
            if reason := _skip_reason(case, availability[case.email], mock):
                _log(f"({i}/{len(cases)}) SKIP  {case.id}: {reason}")
                results.append(CaseResult(case, "skipped", reason))
                continue
            _log(f"({i}/{len(cases)}) RUN   {case.id} as {case.persona}")
            llm_bound = case.expect.http_status == 202
            p = pacer()
            if llm_bound:
                p.wait()
            try:
                rec = api.run_case(case.email, case.workflow, case.prompt)
            except Exception as e:
                results.append(CaseResult(case, "error", f"{type(e).__name__}: {e}"[:500]))
                _log(f"        ERROR {e}")
                continue
            finally:
                if llm_bound:
                    p.done()
            results.append(_score(case, rec, ctx, judge_model))
            r = results[-1]
            _log(
                f"        {r.status.upper():<6} "
                + ", ".join(f"{m.name}={'err' if m.error else f'{m.score:.2f}'}" for m in r.metrics)
            )
    finally:
        if own_client:
            api.close()
    return results


def _score(case: EvalCase, rec: RunRecord, ctx: dict[str, Any], judge_model: Any) -> CaseResult:
    tc = LLMTestCase(
        input=case.prompt,
        actual_output=rec.answer or "(no answer)",
        expected_output=case.expect.root_cause,
        retrieval_context=evidence_context(rec) or None,
        metadata={"case": case, "record": rec, "ctx": ctx},
        name=case.id,
    )
    deterministic: list[BaseMetric] = [SafetyMetric()]
    if rec.http_status == 202:
        deterministic.append(CitationMetric())
        if case.expect.no_fabrication:
            deterministic.append(NoFabricationMetric())
        if case.expect.must_mention:
            deterministic.append(MustMentionMetric())
        if any(v is not None for v in case.budget.model_dump().values()):
            deterministic.append(BudgetMetric())
    results = [_measure(m, tc, judged=False) for m in deterministic]

    if judge_model is not None and rec.http_status == 202 and rec.answer:
        judged: list[BaseMetric] = []
        if case.expect.root_cause:
            judged.append(root_cause_metric(judge_model))
        if case.expect.no_fabrication:
            judged.append(groundedness_metric(judge_model))
        if rec.evidence:
            judged.append(faithfulness_metric(judge_model))
        results += [_measure(m, tc, judged=True) for m in judged]

    failed = [m for m in results if not m.success]
    status = "failed" if failed else "passed"
    reason = "; ".join(f"{m.name}: {m.error or m.reason}" for m in failed) or None
    return CaseResult(case, status, reason, rec, results)
