"""Publishes the dataset and per-case scores to Langfuse (best-effort; evals never fail because of it)."""

from typing import Any

import httpx

from careops_evals.dataset import EvalCase
from careops_evals.runner import CaseResult
from careops_evals.settings import EvalSettings

DATASET_NAME = "careops-golden"


def _item(case: EvalCase) -> dict[str, Any]:
    return {
        "dataset_name": DATASET_NAME,
        "id": case.id,
        "input": {"persona": case.persona, "workflow": case.workflow, "prompt": case.prompt},
        "expected_output": case.expect.model_dump(exclude_defaults=True) or None,
        "metadata": {"suite": case.suite, "scenario_id": case.scenario_id, "tags": case.tags},
    }


def publish(s: EvalSettings, cases: list[EvalCase], results: list[CaseResult], run_name: str) -> str:
    if not s.langfuse_enabled:
        return "skipped (Langfuse not configured)"
    from langfuse import Langfuse

    assert s.langfuse_secret_key is not None
    secret = s.langfuse_secret_key.get_secret_value()
    lf = Langfuse(public_key=s.langfuse_public_key, secret_key=secret, host=s.langfuse_host)
    linked = scored = 0
    try:
        lf.create_dataset(name=DATASET_NAME, description="CareOps Copilot golden + safety eval cases")
        for case in cases:
            lf.create_dataset_item(**_item(case))
        with httpx.Client(
            base_url=str(s.langfuse_host).rstrip("/"), auth=(str(s.langfuse_public_key), secret), timeout=15
        ) as http:
            for r in results:
                trace_id = ((r.record.run if r.record else None) or {}).get("trace_id")
                if not trace_id:
                    continue
                # Link the API's own trace into a dataset run (no public SDK helper for external traces).
                resp = http.post(
                    "/api/public/dataset-run-items",
                    json={"runName": run_name, "datasetItemId": r.case.id, "traceId": trace_id},
                )
                linked += resp.is_success
                for m in r.metrics:
                    if m.score is None:
                        continue
                    lf.create_score(
                        name=f"eval.{m.name}",
                        value=m.score,
                        trace_id=trace_id,
                        data_type="NUMERIC",
                        comment=(m.reason or "")[:1000],
                        metadata={"eval_run": run_name, "case_id": r.case.id, "passed": m.success},
                    )
                    scored += 1
        lf.flush()
    except Exception as e:
        return f"failed: {type(e).__name__}: {e}"[:300]
    finally:
        lf.shutdown()
    return f"dataset '{DATASET_NAME}' ({len(cases)} items), {linked} runs linked, {scored} scores"
