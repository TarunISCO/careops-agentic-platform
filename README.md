# CareOps Copilot

**An enterprise agentic operations platform: AI agents that investigate, reason, act and verify, with a human in charge of every consequential decision.**

CareOps Copilot runs against **Northwind Health**, a fictional multi-facility healthcare provider with a realistic synthetic enterprise dataset of about 4–5M rows. Staff ask operational questions in plain language. Agents query systems through governed tools, cite the evidence behind every claim, and propose actions such as opening a ticket or notifying a stakeholder. Every proposed action waits for an authorised human, and every step lands in a tamper-evident audit trail.

> Status: **Milestone 1 (Foundation) is complete.** The governed agent runtime, RBAC, approvals, audit, observability, evals, CI and containers are in place. The three flagship workflows ship in the next milestones; see [Roadmap](#roadmap).

---

## Why it matters

Most agent demos stop at "the model called a tool". Enterprises can't. They need to know **who** allowed an agent to act, **why** it acted, **what evidence** it relied on, **what it cost**, and that it **cannot** go around the rules. CareOps Copilot treats those as product features, not afterthoughts.

| Production guarantee | How it's enforced |
|---|---|
| **Human approval for consequential actions** | Write and critical tools pause the run (LangGraph interrupt, Postgres-checkpointed). Approvers can approve, reject or **edit the arguments**. Separation of duties stops requesters from approving their own actions. Tools without a stated rationale are blocked. |
| **Role-based tool permissions** | One declarative policy ([policy.py](apps/api/src/careops/rbac/policy.py)) drives API guards, the agent's tool list and UI capabilities. An agent never sees tools its user can't use. |
| **Agent audit trail** | A hash-chained, append-only audit log covers runs, LLM steps, tool calls, approvals and logins, with a chain verifier (`careops verify-audit`) and an auditor view in the UI. |
| **Evidence and citations** | Tools return structured evidence. Answers cite `[source_type:source_id]` inline, and the server **strips citations that don't resolve to evidence the run actually collected**. |
| **Cost and latency monitoring** | Per-step tokens, cost and latency are stored on every run and traced to **Langfuse**. Eval budgets gate regressions. |
| **Failure recovery** | Durable checkpoints resume interrupted runs after restart. The LLM gateway retries and falls back across models, tool calls have timeouts and bounded retries, and live updates fall back from Redis streaming to polling. |
| **Evaluation datasets** | A **DeepEval** harness covers golden and safety datasets, deterministic safety/citation/fabrication metrics, LLM-judged groundedness, and results synced to Langfuse datasets. The safety suite runs in CI. |

Further protections: PHI is scrubbed from tool output before it reaches an LLM, per-user model API keys are encrypted at rest (Fernet), refresh tokens rotate with reuse detection, and the agent never sees or handles credentials.

## Architecture

```mermaid
flowchart LR
    U[Staff persona] --> W["Web (Next.js 16, BFF)<br/>runs · approvals · audit · models"]
    W -->|httpOnly session| A["API (FastAPI)<br/>auth · RBAC · approvals · audit"]
    A --> G["Agent runtime (LangGraph)<br/>Postgres checkpoints"]
    G --> L["LLM gateway (LiteLLM)<br/>Ollama · OpenAI · Azure OpenAI · Anthropic · Gemini"]
    G --> T["Tool gateway<br/>permission + approval + PHI redaction"]
    T -->|MCP streamable HTTP| M["MCP servers<br/>ticketing · notifications"]
    A & M --> P[(PostgreSQL<br/>app + synthetic enterprise data)]
    A --> R[(Redis<br/>live run events)]
    A --> Q[(Qdrant<br/>RAG, upcoming)]
    G -. traces .-> F[Langfuse]
    E["Evals (DeepEval)"] -->|real API over HTTP| A
    E -. scores .-> F
```

| Layer | Technology |
|---|---|
| Frontend | Next.js 16 (App Router, React 19), Tailwind CSS 4, shadcn/ui; server-side BFF with httpOnly cookies |
| Backend | FastAPI, SQLAlchemy 2 (async), Alembic, structlog |
| Agents | LangGraph with a Postgres checkpointer; LiteLLM gateway (local Ollama or hosted providers per user) |
| Tools | Model Context Protocol (streamable HTTP) servers for mock enterprise systems |
| Data | PostgreSQL 17 (`ops` schema: facilities, encounters, claims, invoices, inventory, staffing, incidents, tickets, …), Redis, Qdrant |
| Observability | Langfuse (self-hosted), structured JSON logs with request ids |
| Evaluation | DeepEval: golden and safety datasets, Langfuse dataset runs |
| Delivery | Docker (non-root multi-stage images), Docker Compose, GitHub Actions CI |

### Personas

The demo users are seeded by `careops seed-users`. They all share the bootstrap admin password from `.env`.

| Persona | Email | Can do |
|---|---|---|
| Admin | `admin@careops.local` | Everything |
| Analyst (Avery) | `analyst@careops.local` | Run agents and query data; read-only, so the agent is never offered write tools |
| Ops engineer (Oren) | `opsengineer@careops.local` | Tickets, notifications, infra operations; approves ticketing and infra actions |
| Finance approver (Fiona) | `finance@careops.local` | Finance data; approves financial actions |
| Ops manager (Morgan) | `opsmanager@careops.local` | Unmasked PHI, scheduling, records; approves notifications, scheduling and data changes |
| Auditor (Aditi) | `auditor@careops.local` | Audit trail and approvals, read-only; cannot run agents |

## Getting started

### Option A: everything in containers

Requires Docker with Compose v2.24 or newer.

```powershell
Copy-Item .env.example .env     # then set ENCRYPTION_KEY and replace every secret
docker compose --profile infra up -d --build
docker compose exec api careops datagen        # synthetic enterprise data (~4–5M rows; --scale 0.02 for a quick set)
```

Open http://localhost:3000 (Langfuse: http://localhost:3001, Mailpit: http://localhost:8025). The API container applies migrations and seeds users on start.

- **LLMs:** the containers call the host's Ollama through `host.docker.internal:11434`. OpenAI, Azure OpenAI, Anthropic and Gemini can be added per user under **Settings → Models**.
- **Managed infrastructure:** omit `--profile infra` and point the apps at your services with `CONTAINER_DATABASE_URL`, `CONTAINER_MCP_DATABASE_URL`, `CONTAINER_REDIS_URL`, `CONTAINER_QDRANT_URL`, `CONTAINER_LANGFUSE_HOST`, `CONTAINER_SMTP_HOST`/`PORT` and `CONTAINER_OLLAMA_BASE_URL`.
- **Host ports** can be changed with `WEB_HOST_PORT`, `API_HOST_PORT` and `MCP_HOST_PORT`. Set `SEED_DEMO_USERS=false` and `DEMO_MODE=false` to disable the demo personas.

### Option B: local development

Requires Python 3.12, [uv](https://docs.astral.sh/uv/), Node 22 and Docker (for infrastructure only).

```powershell
Copy-Item .env.example .env
docker compose --profile infra up -d postgres redis qdrant minio mailpit clickhouse langfuse-web langfuse-worker

cd apps/api
uv sync
uv run alembic upgrade head
uv run careops seed-users
uv run careops datagen --scale 0.02     # quick dataset; omit --scale for the full ~4–5M rows
uv run careops serve                     # http://127.0.0.1:8000  (OpenAPI at /docs)

cd ../../services/mcp; uv sync; uv run careops-mcp    # http://127.0.0.1:8100

cd ../../apps/web
Copy-Item .env.example .env.local        # DEMO_MODE / DEMO_PASSWORD for one-click persona login
npm ci; npm run dev                      # http://localhost:3000
```

Then add a model under **Settings → Models**, for example Ollama `qwen3:8b`, and start a run.

## Quality

| Suite | Command | What it proves |
|---|---|---|
| API unit and integration | `cd apps/api; uv run pytest` | Approval flow end to end (approve with edits, reject, SoD, missing rationale), citation integrity, LLM outage, audit chain, SSE fallback |
| MCP | `cd services/mcp; uv run pytest` | Mock enterprise tools |
| Web e2e (Playwright) | `cd apps/web; npm run test:e2e` | Persona flows through the real web → API → MCP → Postgres path with a deterministic mock LLM ([details](apps/web/e2e/README.md)) |
| Evals (DeepEval) | `cd evals; uv run careops-evals run` | Safety gates, RBAC, groundedness, citations, cost/latency budgets; judged by a configurable LLM ([details](evals/README.md)) |

CI ([ci.yml](.github/workflows/ci.yml)) runs lint, formatting, type checks and tests for every package, a production web build, the deterministic safety eval suite against a mock LLM, and the container image builds.

> Local LLM evals are paced (`--pace-seconds`) so a single workstation GPU isn't saturated.

## Roadmap

| Milestone | Scope | Status |
|---|---|---|
| **M1: Foundation** | Governed agent runtime, RBAC, approvals, audit, MCP tools, web app, Langfuse, eval harness, CI, containers | ✅ Done |
| **M2: Agentic Text-to-SQL and insights** | Schema-aware SQL agent with validation, safe execution and cited business insights | Planned |
| **M3: Multi-agent root-cause investigation** | Coordinated specialist agents correlating operations, IT and staffing signals | Planned |
| **M4: Document intelligence and resolution** | RAG over contracts and invoices; discrepancy detection and approved resolution actions | Planned |
| **M5: Cloud deployment** | Managed infrastructure and a hosted demo | Planned |

The synthetic dataset already contains **planted, ground-truthed scenarios** (a payer denial spike, an ED wait-time surge, an IV-supply stockout and invoice pricing variance). The golden eval cases for these scenarios are written and activate automatically as each workflow ships.

## Repository layout

```text
apps/api        FastAPI backend, agent runtime, RBAC, audit, synthetic data generator
apps/web        Next.js web app (BFF) and Playwright e2e tests
services/mcp    MCP servers for mock enterprise systems (ticketing, notifications)
evals           DeepEval harness and datasets
infra           Infrastructure bootstrap (Postgres init)
```

## License

[MIT](LICENSE) © 2026 Tarun
