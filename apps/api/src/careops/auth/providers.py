"""Authentication providers.

`AuthProvider` is the extension point for industry-standard identity systems. The built-in
`LocalJWTProvider` verifies tokens issued by this API. An OIDC provider (Keycloak, Entra ID,
Auth0, Okta) only needs to validate the IdP-issued token against its JWKS and map claims to a
`Principal`; nothing downstream (RBAC, audit, agents) changes.
"""

import uuid
from dataclasses import dataclass, field
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from careops.core.errors import AuthenticationError
from careops.core.security import decode_token
from careops.db.models import User
from careops.rbac.policy import Permission, permissions_for


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    email: str
    full_name: str
    roles: tuple[str, ...]
    permissions: frozenset[Permission] = field(default_factory=frozenset)

    @classmethod
    def from_user(cls, user: User) -> "Principal":
        return cls(
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            roles=tuple(user.roles),
            permissions=permissions_for(user.roles),
        )

    def has(self, permission: Permission) -> bool:
        return permission in self.permissions


class AuthProvider(Protocol):
    name: str

    async def authenticate(self, token: str, session: AsyncSession) -> Principal: ...


class LocalJWTProvider:
    name = "local"

    async def authenticate(self, token: str, session: AsyncSession) -> Principal:
        payload = decode_token(token, "access")
        try:
            user_id = uuid.UUID(payload["sub"])
        except ValueError as e:
            raise AuthenticationError("Invalid subject") from e
        user = await session.get(User, user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("User inactive or not found")
        return Principal.from_user(user)


_providers: dict[str, AuthProvider] = {"local": LocalJWTProvider()}


def get_provider(name: str = "local") -> AuthProvider:
    return _providers[name]


def register_provider(provider: AuthProvider) -> None:
    _providers[provider.name] = provider
