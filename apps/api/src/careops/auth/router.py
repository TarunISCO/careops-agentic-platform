from fastapi import APIRouter, Request, status
from pydantic import BaseModel, Field

from careops.auth import service
from careops.auth.deps import CurrentPrincipal, SessionDep
from careops.core.validation import Email
from careops.rbac.policy import APPROVER_ROLES, ActionCategory, Role

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: Email
    password: str = Field(min_length=1, max_length=256)


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    expires_in: int
    token_type: str = "bearer"


class MeResponse(BaseModel):
    id: str
    email: str
    full_name: str
    roles: list[str]
    permissions: list[str]
    can_approve: list[ActionCategory]


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, request: Request, session: SessionDep) -> TokenResponse:
    pair = await service.login(session, body.email, body.password, request.state.request_id)
    return TokenResponse(**pair.__dict__)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(body: RefreshRequest, request: Request, session: SessionDep) -> TokenResponse:
    pair = await service.refresh(session, body.refresh_token, request.state.request_id)
    return TokenResponse(**pair.__dict__)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(body: RefreshRequest, request: Request, session: SessionDep) -> None:
    await service.logout(session, body.refresh_token, request.state.request_id)


@router.get("/me", response_model=MeResponse)
async def me(principal: CurrentPrincipal) -> MeResponse:
    roles = {Role(r) for r in principal.roles if r in Role._value2member_map_}
    return MeResponse(
        id=str(principal.user_id),
        email=principal.email,
        full_name=principal.full_name,
        roles=list(principal.roles),
        permissions=sorted(principal.permissions),
        can_approve=[c for c, allowed in APPROVER_ROLES.items() if roles & allowed],
    )
