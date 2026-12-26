import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from careops.audit import service as audit
from careops.core.config import get_settings
from careops.core.errors import AuthenticationError
from careops.core.security import create_token, decode_token, hash_password, verify_password
from careops.db.models import RefreshToken, User

# Constant-time-ish defence against user enumeration: verify against a dummy hash when
# the user does not exist so response timing is similar.
_DUMMY_HASH = hash_password("dummy-password-for-timing")


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int
    token_type: str = "bearer"


async def _issue(session: AsyncSession, user: User, family_id: str | None = None) -> TokenPair:
    s = get_settings()
    access, _ = create_token(str(user.id), "access", {"roles": user.roles})
    refresh, jti = create_token(str(user.id), "refresh")
    session.add(
        RefreshToken(
            jti=jti,
            user_id=user.id,
            family_id=family_id or uuid.uuid4().hex,
            expires_at=datetime.now(UTC) + timedelta(days=s.jwt_refresh_ttl_days),
        )
    )
    return TokenPair(access, refresh, s.jwt_access_ttl_minutes * 60)


async def login(session: AsyncSession, email: str, password: str, request_id: str | None) -> TokenPair:
    user = await session.scalar(select(User).where(User.email == email.lower()))
    ok = verify_password(password, user.password_hash if user and user.password_hash else _DUMMY_HASH)
    if not user or not ok or not user.is_active:
        await audit.record(
            session,
            actor_type="user",
            actor_id=email.lower(),
            action="auth.login",
            outcome="denied",
            request_id=request_id,
        )
        await session.commit()
        raise AuthenticationError("Invalid email or password")
    user.last_login_at = datetime.now(UTC)
    pair = await _issue(session, user)
    await audit.record(
        session,
        actor_type="user",
        actor_id=str(user.id),
        action="auth.login",
        request_id=request_id,
    )
    await session.commit()
    return pair


async def _within_rotation_grace(session: AsyncSession, stored: RefreshToken, now: datetime) -> bool:
    """A just-rotated token may be replayed briefly (parallel requests racing on refresh), but
    only while its family is still live, so tokens killed by logout/theft detection never qualify."""
    grace = timedelta(seconds=get_settings().jwt_refresh_reuse_grace_seconds)
    if stored.rotated_at is None or now - stored.rotated_at > grace:
        return False
    live = await session.scalar(
        select(RefreshToken.jti)
        .where(
            RefreshToken.family_id == stored.family_id,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > now,
        )
        .limit(1)
    )
    return live is not None


async def refresh(session: AsyncSession, refresh_token: str, request_id: str | None) -> TokenPair:
    payload = decode_token(refresh_token, "refresh")
    stored = await session.get(RefreshToken, payload["jti"], with_for_update=True)
    if stored is None:
        raise AuthenticationError("Unknown refresh token")
    now = datetime.now(UTC)
    if stored.revoked_at is not None and await _within_rotation_grace(session, stored, now):
        user = await session.get(User, stored.user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("User inactive or not found")
        pair = await _issue(session, user, family_id=stored.family_id)
        await audit.record(
            session,
            actor_type="user",
            actor_id=str(user.id),
            action="auth.refresh_grace_reuse",
            request_id=request_id,
            details={"family_id": stored.family_id},
        )
        await session.commit()
        return pair
    if stored.revoked_at is not None:
        # Reuse of a rotated token => likely theft. Revoke the whole family.
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == stored.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
        await audit.record(
            session,
            actor_type="user",
            actor_id=str(stored.user_id),
            action="auth.refresh_reuse_detected",
            outcome="denied",
            request_id=request_id,
            details={"family_id": stored.family_id},
        )
        await session.commit()
        raise AuthenticationError("Refresh token reuse detected; session revoked")
    user = await session.get(User, stored.user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("User inactive or not found")
    stored.revoked_at = now
    stored.rotated_at = now
    pair = await _issue(session, user, family_id=stored.family_id)
    await session.commit()
    return pair


async def logout(session: AsyncSession, refresh_token: str, request_id: str | None) -> None:
    try:
        payload = decode_token(refresh_token, "refresh")
    except AuthenticationError:
        return
    stored = await session.get(RefreshToken, payload["jti"])
    if stored is None:
        return
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == stored.family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    await audit.record(
        session, actor_type="user", actor_id=str(stored.user_id), action="auth.logout", request_id=request_id
    )
    await session.commit()
