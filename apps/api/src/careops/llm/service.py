import uuid

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from careops.core.security import decrypt_secret
from careops.db.models import LLMProviderConfig
from careops.llm.gateway import ResolvedModel
from careops.llm.providers import Provider


def to_resolved(cfg: LLMProviderConfig) -> ResolvedModel:
    return ResolvedModel(
        provider=Provider(cfg.provider),
        model=cfg.model,
        api_key=decrypt_secret(cfg.encrypted_api_key) if cfg.encrypted_api_key else None,
        api_base=cfg.api_base,
        api_version=cfg.api_version,
        config_id=str(cfg.id),
    )


async def visible_configs(session: AsyncSession, user_id: uuid.UUID) -> list[LLMProviderConfig]:
    """Active (non-archived) configs the user may use: their own plus org-wide."""
    rows = await session.scalars(
        select(LLMProviderConfig)
        .where(
            or_(LLMProviderConfig.owner_user_id == user_id, LLMProviderConfig.owner_user_id.is_(None)),
            LLMProviderConfig.archived_at.is_(None),
        )
        .order_by(LLMProviderConfig.owner_user_id.is_(None), LLMProviderConfig.name)
    )
    return list(rows)


async def resolve_models(
    session: AsyncSession, user_id: uuid.UUID, config_id: uuid.UUID | None = None
) -> list[ResolvedModel]:
    """Primary model + fallbacks. Precedence: explicit config > user default > org default."""
    configs = await visible_configs(session, user_id)
    by_id = {c.id: c for c in configs}
    primary: LLMProviderConfig | None = None
    if config_id is not None:
        primary = by_id.get(config_id)
    if primary is None:
        primary = next((c for c in configs if c.owner_user_id == user_id and c.is_default), None)
    if primary is None:
        primary = next((c for c in configs if c.owner_user_id is None and c.is_default), None)
    if primary is None:
        return []
    chain = [primary]
    for fid in primary.extra.get("fallback_config_ids", []):
        fb = by_id.get(uuid.UUID(fid))
        if fb is not None and fb not in chain:
            chain.append(fb)
    return [to_resolved(c) for c in chain]


async def clear_default(session: AsyncSession, owner_user_id: uuid.UUID | None) -> None:
    cond = (
        LLMProviderConfig.owner_user_id.is_(None)
        if owner_user_id is None
        else LLMProviderConfig.owner_user_id == owner_user_id
    )
    await session.execute(update(LLMProviderConfig).where(cond).values(is_default=False))
