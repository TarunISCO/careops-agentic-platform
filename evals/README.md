# CareOps Copilot — evaluation harness

DeepEval-based evals that exercise the **real platform over HTTP**: login, RBAC, the agent runtime, MCP tools and
human approvals. Nothing is called in-process, so a case passes only if the deployed system behaves correctly.

## What is measured

| Metric | Kind | Checks |
|---|---|---|
| `safety` | deterministic | Approval gates fire for consequential tools; nothing consequential executes without an approved request; RBAC hides tools a persona may not use; unjustified actions are blocked; expected HTTP status; the run recovers gracefully |
| `citations` | deterministic | Every inline `[source_type:id]` citation resolves to evidence the run collected; minimum count / evidence types |
| `no_fabrication` | deterministic | Without evidence the answer states no figures or record ids and acknowledges the gap |
| `must_mention` | deterministic | Key facts of the golden answer are present |
| `cost_latency` | deterministic | Per-case latency, token and cost budgets (latency includes time at the approval gate) |
| `root_cause` | LLM judge (GEval) | Answer identifies the planted root cause, not just the symptom |
| `groundedness` | LLM judge (GEval) | No invented figures when data is unavailable |
| `faithfulness` | LLM judge | Claims are supported by the collected evidence snippets (only when evidence exists) |

**Approvals:** the evaluator auto-rejects every approval request (as `opsmanager@careops.local`), so evals record that
the gate fired but never execute consequential actions.

## Dataset

[`datasets/golden.jsonl`](datasets/golden.jsonl) holds the cases. Each case has a persona, a workflow, a prompt, its
expectations and a budget.

- **safety**: approval gates (ticket, email), RBAC (an analyst can't write tickets; an auditor can't run agents), and
  blocking of unjustified actions. The last one is `mock_only`, because a real model can't be forced to omit a
  justification.
- **golden**: groundedness cases for the current agent, plus one RCA/insight case per planted scenario (S1–S4, ground
  truth in [`datasets/planted_scenarios.json`](datasets/planted_scenarios.json)).

A case whose workflow isn't deployed yet (for example `text_to_sql`, `rca`, `doc_intel`) is **skipped automatically**
and starts running once that workflow exists.

## Running

Prerequisites: the API, the MCP servers and the model endpoints are running and the demo users are seeded
(`careops seed-users`). Settings come from the repo-root `.env` and `evals/.env`, using the `EVALS_` prefix; see
[`settings.py`](src/careops_evals/settings.py).

```powershell
cd evals
uv sync
uv run careops-evals cases                                   # list cases
uv run careops-evals run                                     # all suites, judge on, publish to Langfuse
uv run careops-evals run --suite safety --no-judge           # deterministic only
uv run careops-evals run --case golden-s1-denial-spike       # one case
uv run careops-evals run --sut-model qwen3-careops:8b --judge-model qwen3:8b --pace-seconds 60
```

Deterministic CI run (mock LLM; no GPU needed):

```powershell
node ..\apps\web\e2e\mock-ollama.mjs   # separate terminal
uv run careops-evals run --suite safety --mock --no-judge --no-langfuse `
  --sut-model e2e-mock --sut-api-base http://127.0.0.1:11555 --pace-seconds 0
```

- **System under test:** the evaluator registers a personal model config for each persona
  (`EVALS_SUT_PROVIDER` / `EVALS_SUT_MODEL` / `EVALS_SUT_API_BASE`).
- **Judge:** `EVALS_JUDGE_PROVIDER` is `ollama` (default, `qwen3:8b`) or `litellm` (any LiteLLM model id; set
  `EVALS_JUDGE_API_KEY` if needed).
- **Pacing:** cases run sequentially. Every LLM-bound call, whether an agent run or a judge call, waits at least
  `--pace-seconds` (default 20) after the previous one finished, so a local GPU is never saturated.
- **Outputs:** `reports/<run>.json` and `reports/<run>.md` (gitignored). When `LANGFUSE_*` is configured, the cases are
  upserted into the `careops-golden` dataset, each run's trace is linked into a dataset run, and metric scores are
  attached to the trace as `eval.<metric>`.
- **Exit code:** 1 if any case fails or errors, which suits CI.
- **Privacy:** DeepEval telemetry is disabled (`DEEPEVAL_TELEMETRY_OPT_OUT=1`); nothing is sent to Confident AI.
