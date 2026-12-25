import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select

from careops.audit.service import verify_chain
from careops.auth.deps import SessionDep, require
from careops.auth.providers import Principal
from careops.db.models import AuditEvent
from careops.rbac.policy import Permission

router = APIRouter(prefix="/audit", tags=["audit"])
Auditor = Annotated[Principal, Depends(require(Permission.AUDIT_READ))]


class AuditEventOut(BaseModel):
    id: int
    occurred_at: datetime
    actor_type: str
    actor_id: str
    action: str
    resource_type: str | None
    resource_id: str | None
    outcome: str
    run_id: uuid.UUID | None
    phi_accessed: bool
    details: dict[str, Any]
    hash: str
    prev_hash: str

    model_config = {"from_attributes": True}


class VerifyOut(BaseModel):
    valid: bool
    events_checked: int
    first_broken_id: int | None
    reason: str | None


@router.get("/events", response_model=list[AuditEventOut])
async def list_events(
    _: Auditor,
    session: SessionDep,
    action: str | None = None,
    run_id: uuid.UUID | None = None,
    actor_id: str | None = None,
    before_id: int | None = None,
    limit: int = Query(default=100, le=500),
) -> list[AuditEventOut]:
    q = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)
    if action:
        q = q.where(AuditEvent.action == action)
    if run_id:
        q = q.where(AuditEvent.run_id == run_id)
    if actor_id:
        q = q.where(AuditEvent.actor_id == actor_id)
    if before_id:
        q = q.where(AuditEvent.id < before_id)
    return [AuditEventOut.model_validate(e) for e in (await session.scalars(q)).all()]


@router.get("/verify", response_model=VerifyOut)
async def verify(_: Auditor, session: SessionDep) -> VerifyOut:
    r = await verify_chain(session)
    return VerifyOut(**r.__dict__)
