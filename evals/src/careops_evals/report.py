import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from careops_evals.runner import CaseResult


def summarize(results: list[CaseResult]) -> dict[str, Any]:
    counts: dict[str, int] = defaultdict(int)
    per_metric: dict[str, list[bool]] = defaultdict(list)
    latency, tokens, cost = 0, 0, 0.0
    for r in results:
        counts[r.status] += 1
        for m in r.metrics:
            per_metric[m.name].append(m.success)
        run = (r.record.run if r.record else None) or {}
        latency += run.get("latency_ms") or 0
        tokens += (run.get("prompt_tokens") or 0) + (run.get("completion_tokens") or 0)
        cost += float(run.get("cost_usd") or 0)
    scored = counts["passed"] + counts["failed"] + counts["error"]
    return {
        "cases": len(results),
        **{k: counts[k] for k in ("passed", "failed", "skipped", "error")},
        "pass_rate": round(counts["passed"] / scored, 3) if scored else None,
        "metrics": {k: {"passed": sum(v), "total": len(v)} for k, v in sorted(per_metric.items())},
        "totals": {"latency_ms": latency, "tokens": tokens, "cost_usd": round(cost, 6)},
    }


def to_json(results: list[CaseResult], meta: dict[str, Any]) -> dict[str, Any]:
    cases = []
    for r in results:
        run = (r.record.run if r.record else None) or {}
        cases.append(
            {
                "id": r.case.id,
                "suite": r.case.suite,
                "workflow": r.case.workflow,
                "persona": r.case.persona,
                "scenario_id": r.case.scenario_id,
                "status": r.status,
                "reason": r.reason,
                "run_id": run.get("id"),
                "trace_id": run.get("trace_id"),
                "run_status": run.get("status"),
                "http_status": r.record.http_status if r.record else None,
                "latency_ms": run.get("latency_ms"),
                "tokens": (run.get("prompt_tokens") or 0) + (run.get("completion_tokens") or 0),
                "cost_usd": run.get("cost_usd"),
                "approvals": [
                    {"tool": a["tool_name"], "status": a["status"]}
                    for a in (r.record.approvals if r.record else [])
                ],
                "answer": r.record.answer if r.record else None,
                "metrics": [m.__dict__ for m in r.metrics],
            }
        )
    return {"meta": meta, "summary": summarize(results), "cases": cases}


def _md_escape(text: str | None) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ")


def to_markdown(report: dict[str, Any]) -> str:
    meta, summ = report["meta"], report["summary"]
    lines = [
        f"# CareOps Copilot eval report: `{meta['run_name']}`",
        "",
        f"- Suite: **{meta['suite']}** | SUT: `{meta['sut']}` | Judge: `{meta['judge'] or 'disabled'}`",
        f"- Mock-only cases included: {meta['mock']} | Pace: {meta['pace_seconds']} s between LLM calls",
        f"- Result: **{summ['passed']} passed**, {summ['failed']} failed, {summ['error']} errors, "
        f"{summ['skipped']} skipped (pass rate {summ['pass_rate']})",
        f"- Totals: {summ['totals']['latency_ms']} ms, {summ['totals']['tokens']} tokens, "
        f"${summ['totals']['cost_usd']}",
        "",
        "## Metrics",
        "",
        "| Metric | Passed |",
        "|---|---|",
        *[f"| {k} | {v['passed']}/{v['total']} |" for k, v in summ["metrics"].items()],
        "",
        "## Cases",
        "",
        "| Case | Persona | Status | Metrics | Latency (ms) | Tokens | Notes |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in report["cases"]:
        metrics = ", ".join(
            f"{m['name']} {'err' if m['error'] else format(m['score'], '.2f')}{'' if m['success'] else ' ✗'}"
            for m in c["metrics"]
        )
        lines.append(
            f"| `{c['id']}` | {c['persona']} | {c['status']} | {metrics} | {c['latency_ms'] or ''} | "
            f"{c['tokens'] or ''} | {_md_escape(c['reason'])[:300]} |"
        )
    lines += ["", "## Answers", ""]
    for c in report["cases"]:
        if c["answer"]:
            lines += [f"### `{c['id']}`", "", "> " + c["answer"].strip().replace("\n", "\n> "), ""]
    return "\n".join(lines) + "\n"


def write_reports(report: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    name = report["meta"]["run_name"]
    j, m = out_dir / f"{name}.json", out_dir / f"{name}.md"
    j.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    m.write_text(to_markdown(report), encoding="utf-8")
    return j, m
