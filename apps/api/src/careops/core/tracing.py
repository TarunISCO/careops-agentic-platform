"""Langfuse tracing helpers that degrade to no-ops when Langfuse is not configured."""

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from functools import lru_cache
from typing import Any

from careops.core.config import get_settings
from careops.core.logging import get_logger

log = get_logger(__name__)


class _NoopObservation:
    id = None
    trace_id = None

    def update(self, **_: Any) -> "_NoopObservation":
        return self


@lru_cache
def get_langfuse() -> Any | None:
    s = get_settings()
    if not s.langfuse_enabled:
        return None
    try:
        from langfuse import Langfuse

        assert s.langfuse_secret_key is not None
        return Langfuse(
            public_key=s.langfuse_public_key,
            secret_key=s.langfuse_secret_key.get_secret_value(),
            host=s.langfuse_host,
            environment=s.environment,
        )
    except Exception as e:  # tracing must never take the platform down
        log.warning("langfuse.init_failed", error=str(e))
        return None


@contextmanager
def observation(
    name: str, as_type: str = "span", *, trace_seed: str | None = None, **kwargs: Any
) -> Iterator[Any]:
    """`trace_seed` pins a deterministic trace id, so e.g. every segment of a paused/resumed
    agent run lands in the same trace."""
    client = get_langfuse()
    if client is None:
        yield _NoopObservation()
        return
    if trace_seed is not None:
        kwargs["trace_context"] = {"trace_id": client.create_trace_id(seed=trace_seed)}
    with client.start_as_current_observation(name=name, as_type=as_type, **kwargs) as obs:
        yield obs


def trace_attributes(
    *, user_id: str | None = None, session_id: str | None = None, tags: list[str] | None = None, **meta: Any
) -> Any:
    if get_langfuse() is None:
        return nullcontext()
    from langfuse import propagate_attributes

    return propagate_attributes(
        user_id=user_id, session_id=session_id, tags=tags, metadata={k: str(v) for k, v in meta.items()}
    )


def current_trace_id() -> str | None:
    client = get_langfuse()
    return client.get_current_trace_id() if client else None


def flush() -> None:
    client = get_langfuse()
    if client:
        client.flush()
