"""Tamper-evident audit trail.

Each event's hash = SHA-256(prev_hash || canonical JSON of the event). Appends are serialized
with a transaction-scoped advisory lock so the chain is linear even under concurrency, and a
database trigger rejects UPDATE/DELETE on the table (see the initial migration).
"""

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from careops.db.models import AuditEvent

GENESIS_HASH = "0" * 64
_AUDIT_LOCK_KEY = 0x0CA2E0A5  # arbitrary constant advisory-lock key

ActorType = Literal["user", "agent", "system"]
Outcome = Literal["success", "denied", "failure", "pending"]


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)


def _event_payload(e: AuditEvent) -> dict[str, Any]:
    return {
        "occurred_at": e.occurred_at.astimezone(UTC).isoformat(),
        "actor_type": e.actor_type,
        "actor_id": e.actor_id,
        "action": e.action,
        "resource_type": e.resource_type,
        "resource_id": e.resource_id,
        "outcome": e.outcome,
        "run_id": str(e.run_id) if e.run_id else None,
        "request_id": e.request_id,
        "phi_accessed": e.phi_accessed,
        "details": e.details,
    }


def compute_hash(prev_hash: str, payload: dict[str, Any]) -> str:
    return hashlib.sha256((prev_hash + _canonical(payload)).encode()).hexdigest()


async def record(
    session: AsyncSession,
    *,
    actor_type: ActorType,
    actor_id: str,
    action: str,
    outcome: Outcome = "success",
    resource_type: str | None = None,
    resource_id: str | None = None,
    run_id: uuid.UUID | None = None,
    request_id: str | None = None,
    phi_accessed: bool = False,
    details: dict[str, Any] | None = None,
) -> AuditEvent:
    """Append an audit event within the caller's transaction (caller commits)."""
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _AUDIT_LOCK_KEY})
    prev = await session.scalar(select(AuditEvent.hash).order_by(AuditEvent.id.desc()).limit(1))
    # Round-trip through JSON so the hashed form equals what JSONB will return.
    clean_details = json.loads(_canonical(details or {}))
    event = AuditEvent(
        occurred_at=datetime.now(UTC),
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        run_id=run_id,
        request_id=request_id,
        phi_accessed=phi_accessed,
        details=clean_details,
        prev_hash=prev or GENESIS_HASH,
    )
    event.hash = compute_hash(event.prev_hash, _event_payload(event))
    session.add(event)
    await session.flush()
    return event


@dataclass
class ChainVerification:
    valid: bool
    events_checked: int
    first_broken_id: int | None = None
    reason: str | None = None


async def verify_chain(session: AsyncSession, batch_size: int = 5000) -> ChainVerification:
    prev_hash = GENESIS_HASH
    checked = 0
    last_id = 0
    while True:
        rows = (
            await session.scalars(
                select(AuditEvent).where(AuditEvent.id > last_id).order_by(AuditEvent.id).limit(batch_size)
            )
        ).all()
        if not rows:
            return ChainVerification(valid=True, events_checked=checked)
        for e in rows:
            if e.prev_hash != prev_hash:
                return ChainVerification(False, checked, e.id, "prev_hash does not match previous event")
            if compute_hash(e.prev_hash, _event_payload(e)) != e.hash:
                return ChainVerification(False, checked, e.id, "event content does not match its hash")
            prev_hash = e.hash
            last_id = e.id
            checked += 1
