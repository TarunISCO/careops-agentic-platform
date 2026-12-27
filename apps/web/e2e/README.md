# End-to-end smoke tests

Playwright tests that drive the real web app → API → MCP → Postgres path as different personas.
Only the LLM is mocked: [mock-ollama.mjs](./mock-ollama.mjs) is a deterministic stand-in for
Ollama's `/api/chat`, so the tests exercise the real LiteLLM connector without a GPU or paid model.

## What is covered

- Role-aware navigation (ops engineer vs auditor).
- Human-in-the-loop: a run proposes a consequential ticket, the requester is blocked by separation
  of duties, an ops manager approves, the ticket is created, and the auditor sees the hash-chain
  intact with every step recorded.
- Rejection: a rejected action is never executed.

## Running

Prerequisites: infra (`docker compose --profile infra up -d postgres redis qdrant minio mailpit clickhouse langfuse-web langfuse-worker`), the MCP server and the API are running, the demo
users are seeded, and `apps/web/.env.local` has `DEMO_MODE=true` and `DEMO_PASSWORD`.

```powershell
cd apps/web
npx playwright install chromium   # first time only
npm run test:e2e
```

Playwright starts the mock LLM (port 11555) and `next dev` if they are not already running.
Global setup adds an `E2E mock` model config for the ops-engineer persona (once).

> Each approve-path run creates a real ticket titled `[E2E] …` in the demo database.
