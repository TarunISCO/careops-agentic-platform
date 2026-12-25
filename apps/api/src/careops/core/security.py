"""Password hashing, JWT issuance/verification and at-rest secret encryption."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

from careops.core.config import get_settings
from careops.core.errors import AuthenticationError

_hasher = PasswordHasher()

TokenType = Literal["access", "refresh"]


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _hasher.verify(hashed, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def create_token(subject: str, token_type: TokenType, extra: dict[str, Any] | None = None) -> tuple[str, str]:
    """Returns (token, jti)."""
    s = get_settings()
    now = datetime.now(UTC)
    ttl = (
        timedelta(minutes=s.jwt_access_ttl_minutes)
        if token_type == "access"
        else timedelta(days=s.jwt_refresh_ttl_days)
    )
    jti = uuid.uuid4().hex
    payload: dict[str, Any] = {
        "sub": subject,
        "type": token_type,
        "iss": s.jwt_issuer,
        "iat": now,
        "nbf": now,
        "exp": now + ttl,
        "jti": jti,
        **(extra or {}),
    }
    token = jwt.encode(payload, s.jwt_secret.get_secret_value(), algorithm=s.jwt_algorithm)
    return token, jti


def decode_token(token: str, expected_type: TokenType) -> dict[str, Any]:
    s = get_settings()
    try:
        payload = jwt.decode(
            token,
            s.jwt_secret.get_secret_value(),
            algorithms=[s.jwt_algorithm],
            issuer=s.jwt_issuer,
            options={"require": ["exp", "sub", "type", "jti"]},
        )
    except jwt.ExpiredSignatureError as e:
        raise AuthenticationError("Token expired") from e
    except jwt.PyJWTError as e:
        raise AuthenticationError("Invalid token") from e
    if payload.get("type") != expected_type:
        raise AuthenticationError("Wrong token type")
    return payload


def _fernet() -> Fernet:
    key = get_settings().encryption_key.get_secret_value()
    if not key:
        raise RuntimeError("ENCRYPTION_KEY is not configured")
    return Fernet(key.encode())


def encrypt_secret(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt_secret(ciphertext: str) -> str:
    try:
        return _fernet().decrypt(ciphertext.encode()).decode()
    except InvalidToken as e:
        raise RuntimeError("Unable to decrypt secret; ENCRYPTION_KEY may have changed") from e


def mask_secret(value: str) -> str:
    return f"{value[:3]}…{value[-4:]}" if len(value) > 10 else "••••"
