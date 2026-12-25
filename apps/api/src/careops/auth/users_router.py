import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from careops.audit import service as audit
from careops.auth.deps import SessionDep, require
from careops.auth.providers import Principal
from careops.core.errors import Conflict, NotFound
from careops.core.security import hash_password
from careops.core.validation import Email
from careops.db.models import User
from careops.rbac.policy import Permission, Role

router = APIRouter(prefix="/users", tags=["users"])
Admin = Annotated[Principal, Depends(require(Permission.USERS_MANAGE))]


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    roles: list[str]
    is_active: bool
    auth_provider: str
    last_login_at: datetime | None

    model_config = {"from_attributes": True}


class UserIn(BaseModel):
    email: Email
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=12, max_length=256)
    roles: list[Role] = Field(min_length=1)


class UserPatch(BaseModel):
    roles: list[Role] | None = None
    is_active: bool | None = None

    @field_validator("roles")
    @classmethod
    def _non_empty(cls, v: list[Role] | None) -> list[Role] | None:
        if v is not None and not v:
            raise ValueError("roles cannot be empty")
        return v


@router.get("", response_model=list[UserOut])
async def list_users(_: Admin, session: SessionDep) -> list[UserOut]:
    return [
        UserOut.model_validate(u) for u in (await session.scalars(select(User).order_by(User.email))).all()
    ]


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(body: UserIn, principal: Admin, session: SessionDep, request: Request) -> UserOut:
    if await session.scalar(select(User).where(User.email == body.email.lower())):
        raise Conflict("Email already registered")
    user = User(
        email=body.email.lower(),
        full_name=body.full_name,
        password_hash=hash_password(body.password),
        roles=[r.value for r in body.roles],
    )
    session.add(user)
    await session.flush()
    await audit.record(
        session,
        actor_type="user",
        actor_id=str(principal.user_id),
        action="user.created",
        resource_type="user",
        resource_id=str(user.id),
        request_id=request.state.request_id,
        details={"roles": user.roles},
    )
    await session.commit()
    return UserOut.model_validate(user)


@router.patch("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID, body: UserPatch, principal: Admin, session: SessionDep, request: Request
) -> UserOut:
    user = await session.get(User, user_id)
    if user is None:
        raise NotFound("User not found")
    changes: dict[str, object] = {}
    if body.roles is not None:
        changes["roles"] = {"from": user.roles, "to": [r.value for r in body.roles]}
        user.roles = [r.value for r in body.roles]
    if body.is_active is not None:
        changes["is_active"] = {"from": user.is_active, "to": body.is_active}
        user.is_active = body.is_active
    await audit.record(
        session,
        actor_type="user",
        actor_id=str(principal.user_id),
        action="user.updated",
        resource_type="user",
        resource_id=str(user.id),
        request_id=request.state.request_id,
        details=changes,
    )
    await session.commit()
    return UserOut.model_validate(user)
