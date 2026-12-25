import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from careops.agents.runner import runner
from careops.audit import service as audit
from careops.auth.deps import SessionDep, require
from careops.auth.providers import Principal
from careops.core.errors import Conflict, NotFound, PermissionDenied
from careops.db.models import ApprovalRequest
from careops.rbac.policy import ENFORCE_SEPARATION_OF_DUTIES, ActionCategory, Permission, can_approve

router = APIRouter(prefix="/approvals", tags=["approvals"])
Viewer = Annotated[Principal, Depends(require(Permission.APPROVALS_VIEW))]


class ApprovalOut(BaseModel):
    id: uuid.UUID
    run_id: uuid.UUID
    tool_name: str
    category: str
    risk: str
    arguments: dict[str, Any]
    edited_arguments: dict[str, Any] | None
    rationale: str | None
    evidence: list[dict[str, Any]]
    requested_by: uuid.UUID
    status: str
    decided_by: uuid.UUID | None
    decision_note: str | None
    created_at: datetime
    decided_at: datetime | None
    expires_at: datetime
    can_decide: bool = False

    model_config = {"from_attributes": True}


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=2000)
    edited_arguments: dict[str, Any] | None = None


def _can_decide(p: Principal, a: ApprovalRequest) -> bool:
    if a.status != "pending" or not can_approve(list(p.roles), ActionCategory(a.category)):
        return False
    return not (ENFORCE_SEPARATION_OF_DUTIES and a.requested_by == p.user_id)


def _out(p: Principal, a: ApprovalRequest) -> ApprovalOut:
    out = ApprovalOut.model_validate(a)
    out.can_decide = _can_decide(p, a)
    return out


@router.get("", response_model=list[ApprovalOut])
async def list_approvals(
    principal: Viewer,
    session: SessionDep,
    status: str | None = Query(default="pending"),
    limit: int = Query(default=50, le=200),
) -> list[ApprovalOut]:
    q = select(ApprovalRequest).order_by(ApprovalRequest.created_at.desc()).limit(limit)
    if status:
        q = q.where(ApprovalRequest.status == status)
    return [_out(principal, a) for a in (await session.scalars(q)).all()]


@router.get("/{approval_id}", response_model=ApprovalOut)
async def get_approval(approval_id: uuid.UUID, principal: Viewer, session: SessionDep) -> ApprovalOut:
    a = await session.get(ApprovalRequest, approval_id)
    if a is None:
        raise NotFound("Approval not found")
    return _out(principal, a)


@router.post("/{approval_id}/decision", response_model=ApprovalOut)
async def decide(
    approval_id: uuid.UUID, body: DecisionIn, principal: Viewer, session: SessionDep, request: Request
) -> ApprovalOut:
    a = await session.get(ApprovalRequest, approval_id, with_for_update=True)
    if a is None:
        raise NotFound("Approval not found")
    if a.status != "pending":
        raise Conflict(f"Approval already {a.status}")
    if a.expires_at < datetime.now(UTC):
        raise Conflict("Approval has expired")
    if not can_approve(list(principal.roles), ActionCategory(a.category)):
        await audit.record(
            session,
            actor_type="user",
            actor_id=str(principal.user_id),
            action="approval.decision",
            outcome="denied",
            resource_type="approval",
            resource_id=str(a.id),
            run_id=a.run_id,
            request_id=request.state.request_id,
            details={"reason": "role cannot approve category"},
        )
        await session.commit()
        raise PermissionDenied(f"Your roles cannot approve '{a.category}' actions")
    if ENFORCE_SEPARATION_OF_DUTIES and a.requested_by == principal.user_id:
        raise PermissionDenied("Separation of duties: you cannot approve an action you initiated")

    a.status = "approved" if body.decision == "approve" else "rejected"
    a.decided_by = principal.user_id
    a.decision_note = body.note
    a.decided_at = datetime.now(UTC)
    if body.decision == "approve" and body.edited_arguments is not None:
        a.edited_arguments = body.edited_arguments
    await audit.record(
        session,
        actor_type="user",
        actor_id=str(principal.user_id),
        action="approval.decision",
        resource_type="approval",
        resource_id=str(a.id),
        run_id=a.run_id,
        request_id=request.state.request_id,
        details={
            "decision": a.status,
            "tool": a.tool_name,
            "category": a.category,
            "note": body.note,
            "arguments_edited": a.edited_arguments is not None,
        },
    )
    await session.commit()
    runner.resume(a.run_id, a.id)
    return _out(principal, a)
