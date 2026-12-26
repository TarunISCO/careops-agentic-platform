"""Live run events over Redis pub/sub (durable history lives in agent_steps/agent_runs)."""

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

import redis.asyncio as aioredis

from careops.core.config import get_settings
from careops.core.logging import get_logger

log = get_logger(__name__)


@lru_cache
def _redis() -> aioredis.Redis:
    return aioredis.from_url(
        get_settings().redis_url, decode_responses=True, socket_connect_timeout=5, health_check_interval=30
    )


def _channel(run_id: uuid.UUID | str) -> str:
    return f"careops:run:{run_id}"


async def publish(run_id: uuid.UUID, event: str, data: dict[str, Any] | None = None) -> None:
    msg = {"event": event, "run_id": str(run_id), "at": datetime.now(UTC).isoformat(), "data": data or {}}
    try:
        await _redis().publish(_channel(run_id), json.dumps(msg, default=str))
    except Exception as e:  # live updates are best-effort; DB is the source of truth
        log.warning("events.publish_failed", run_id=str(run_id), error=str(e))


class Subscription:
    """Subscribe *before* reading state from the DB so no event between the two can be missed."""

    def __init__(self, run_id: uuid.UUID) -> None:
        self._channel = _channel(run_id)
        self._pubsub = _redis().pubsub()

    async def __aenter__(self) -> "Subscription":
        await self._pubsub.subscribe(self._channel)
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._pubsub.unsubscribe(self._channel)
        await self._pubsub.aclose()

    async def next(self, wait_s: float) -> dict[str, Any] | None:
        """Next event, or None if nothing arrived within `wait_s` seconds."""
        message = await self._pubsub.get_message(ignore_subscribe_messages=True, timeout=wait_s)
        return json.loads(message["data"]) if message else None


async def subscribe(run_id: uuid.UUID) -> AsyncIterator[dict[str, Any]]:
    pubsub = _redis().pubsub()
    await pubsub.subscribe(_channel(run_id))
    try:
        async for message in pubsub.listen():
            if message.get("type") == "message":
                yield json.loads(message["data"])
    finally:
        await pubsub.unsubscribe(_channel(run_id))
        await pubsub.aclose()


async def ping() -> bool:
    return bool(await _redis().ping())
