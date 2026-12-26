import sys
from pathlib import Path
from typing import Annotated, Any

import typer

from careops_evals import pacing
from careops_evals.client import new_eval_run_name
from careops_evals.dataset import load_cases
from careops_evals.settings import get_settings

app = typer.Typer(no_args_is_help=True, help="CareOps Copilot evaluation harness (DeepEval).")


@app.command("cases")
def list_cases(dataset: Annotated[Path | None, typer.Option(help="JSONL dataset")] = None) -> None:
    """List the cases in the dataset."""
    s = get_settings()
    for c in load_cases(dataset or s.datasets_dir / "golden.jsonl"):
        flags = " [mock-only]" if c.mock_only else ""
        typer.echo(f"{c.suite:<7}{c.workflow:<14}{c.persona:<17}{c.id}{flags}")


@app.command()
def run(
    suite: Annotated[str, typer.Option(help="golden | safety | all")] = "all",
    case: Annotated[list[str] | None, typer.Option(help="Only these case ids (repeatable)")] = None,
    judge: Annotated[bool, typer.Option(help="Run LLM-judged metrics (GEval, Faithfulness)")] = True,
    mock: Annotated[bool, typer.Option(help="Include mock-only cases (SUT is the mock LLM)")] = False,
    langfuse: Annotated[bool, typer.Option(help="Publish dataset + scores to Langfuse")] = True,
    dataset: Annotated[Path | None, typer.Option(help="JSONL dataset")] = None,
    sut_provider: Annotated[str | None, typer.Option(help="Model provider for the agent under test")] = None,
    sut_model: Annotated[str | None, typer.Option(help="Model for the agent under test")] = None,
    sut_api_base: Annotated[str | None, typer.Option(help="Base URL for the agent's model")] = None,
    judge_provider: Annotated[str | None, typer.Option(help="ollama | litellm")] = None,
    judge_model: Annotated[str | None, typer.Option(help="Judge model")] = None,
    judge_base_url: Annotated[str | None, typer.Option(help="Judge base URL")] = None,
    pace_seconds: Annotated[float | None, typer.Option(help="Min gap between LLM-bound calls")] = None,
) -> None:
    """Run eval cases against the live API and write JSON + Markdown reports."""
    from careops_evals.langfuse_sync import publish
    from careops_evals.report import to_json, write_reports
    from careops_evals.runner import run_cases

    overrides: dict[str, Any] = {
        k: v
        for k, v in {
            "sut_provider": sut_provider,
            "sut_model": sut_model,
            "sut_api_base": sut_api_base,
            "judge_provider": judge_provider,
            "judge_model": judge_model,
            "judge_base_url": judge_base_url,
            "pace_seconds": pace_seconds,
        }.items()
        if v is not None
    }
    s = get_settings().model_copy(update=overrides)
    pacing.configure(s.pace_seconds)

    cases = load_cases(dataset or s.datasets_dir / "golden.jsonl")
    if suite != "all":
        cases = [c for c in cases if c.suite == suite]
    if case:
        unknown = set(case) - {c.id for c in cases}
        if unknown:
            raise typer.BadParameter(f"Unknown case id(s) for suite '{suite}': {sorted(unknown)}")
        cases = [c for c in cases if c.id in case]
    if not cases:
        raise typer.BadParameter("No cases selected")

    run_name = new_eval_run_name()
    typer.echo(f"Eval run {run_name}: {len(cases)} case(s), SUT {s.sut_provider}/{s.sut_model}")
    results = run_cases(s, cases, judge=judge, mock=mock)
    report = to_json(
        results,
        {
            "run_name": run_name,
            "suite": suite,
            "sut": f"{s.sut_provider}/{s.sut_model}",
            "judge": f"{s.judge_provider}/{s.judge_model}" if judge else None,
            "mock": mock,
            "pace_seconds": s.pace_seconds,
            "api_url": s.api_url,
        },
    )
    j, m = write_reports(report, s.reports_dir)
    summ = report["summary"]
    typer.echo(
        f"\n{summ['passed']} passed, {summ['failed']} failed, {summ['error']} errors, "
        f"{summ['skipped']} skipped\nReports: {j}\n         {m}"
    )
    if langfuse:
        typer.echo(f"Langfuse: {publish(s, cases, results, run_name)}")
    if summ["failed"] or summ["error"]:
        sys.exit(1)


if __name__ == "__main__":
    app()
