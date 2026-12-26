"""Refresh-token rotation: parallel requests may replay a just-rotated token within the grace
window, but replay after the window or after logout is treated as theft."""

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, update

from careops.core.db import get_sessionmaker
from careops.core.security import decode_token, hash_password
from careops.db.models import RefreshToken, User
from tests.conftest import TEST_PASSWORD

pytestmark = pytest.mark.integration


@pytest.fixture
async def tokens(client: httpx.AsyncClient) -> dict[str, str]:
    email = f"refresh-{uuid.uuid4().hex[:8]}@careops.local"
    async with get_sessionmaker()() as s:
        s.add(
            User(
                email=email,
                full_name="Refresh Test",
                roles=["analyst"],
                password_hash=hash_password(TEST_PASSWORD),
            )
        )
        await s.commit()
    r = await client.post("/auth/login", json={"email": email, "password": TEST_PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()


async def _refresh(client: httpx.AsyncClient, token: str) -> httpx.Response:
    return await client.post("/auth/refresh", json={"refresh_token": token})


async def _live_tokens(family_of: str) -> int:
    jti = decode_token(family_of, "refresh")["jti"]
    async with get_sessionmaker()() as s:
        family = await s.scalar(select(RefreshToken.family_id).where(RefreshToken.jti == jti))
        rows = await s.scalars(
            select(RefreshToken).where(RefreshToken.family_id == family, RefreshToken.revoked_at.is_(None))
        )
        return len(rows.all())


async def test_rotated_token_replayed_within_grace_keeps_session(
    client: httpx.AsyncClient, tokens: dict[str, str]
) -> None:
    old = tokens["refresh_token"]
    first, second = await _refresh(client, old), await _refresh(client, old)
    assert first.status_code == 200 and second.status_code == 200, second.text
    assert (await _refresh(client, first.json()["refresh_token"])).status_code == 200
    assert await _live_tokens(old) == 2


async def test_replay_after_grace_window_revokes_family(
    client: httpx.AsyncClient, tokens: dict[str, str]
) -> None:
    old = tokens["refresh_token"]
    new = (await _refresh(client, old)).json()["refresh_token"]
    async with get_sessionmaker()() as s:
        await s.execute(
            update(RefreshToken)
            .where(RefreshToken.jti == decode_token(old, "refresh")["jti"])
            .values(rotated_at=datetime.now(UTC) - timedelta(seconds=61))
        )
        await s.commit()

    r = await _refresh(client, old)
    assert r.status_code == 401
    assert (await _refresh(client, new)).status_code == 401
    assert await _live_tokens(old) == 0


async def test_replay_after_logout_is_rejected(client: httpx.AsyncClient, tokens: dict[str, str]) -> None:
    old = tokens["refresh_token"]
    new = (await _refresh(client, old)).json()["refresh_token"]
    assert (await client.post("/auth/logout", json={"refresh_token": new})).status_code == 204
    assert (await _refresh(client, old)).status_code == 401
