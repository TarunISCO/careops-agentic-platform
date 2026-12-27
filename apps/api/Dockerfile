# syntax=docker/dockerfile:1
# CareOps Copilot API. Infrastructure (Postgres, Redis, Qdrant, Langfuse, LLM providers) is
# reached through environment variables only; nothing is baked into the image.

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.8.0 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
# Mirrors the repo layout: the CLI resolves the repo root relative to its source file.
WORKDIR /repo/apps/api
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY README.md alembic.ini ./
COPY migrations ./migrations
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev

FROM python:3.12-slim
RUN useradd --system --uid 10001 --no-create-home careops \
    && mkdir -p /repo/evals/datasets && chown careops /repo/evals/datasets
WORKDIR /repo/apps/api
COPY --from=build --chown=careops:careops /repo/apps/api /repo/apps/api
ENV PATH=/repo/apps/api/.venv/bin:$PATH PYTHONUNBUFFERED=1 \
    RUN_MIGRATIONS=true SEED_DEMO_USERS=false
USER careops
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --retries=10 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live')"]
# Migrate and seed the bootstrap admin (idempotent), then run the given command.
ENTRYPOINT ["sh", "-c", "set -e; if [ \"$RUN_MIGRATIONS\" = true ]; then alembic upgrade head; if [ \"$SEED_DEMO_USERS\" = true ]; then careops seed-users --demo; else careops seed-users --no-demo; fi; fi; exec \"$@\"", "--"]
CMD ["careops", "serve", "--host", "0.0.0.0", "--port", "8000"]
