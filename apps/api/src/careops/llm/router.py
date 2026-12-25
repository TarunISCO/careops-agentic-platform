import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field, model_validator

from careops.audit import service as audit
from careops.auth.deps import CurrentPrincipal, SessionDep, require
from careops.auth.providers import Principal
from careops.core.errors import NotFound, PermissionDenied
from careops.core.security import decrypt_secret, encrypt_secret, mask_secret
from careops.db.models import LLMProviderConfig
from careops.llm import gateway
from careops.llm.providers import PROVIDERS, Provider
from careops.llm.service import clear_default, to_resolved, visible_configs
from careops.rbac.policy import Permission

router = APIRouter(prefix="/llm", tags=["llm"])
RunAgents = Annotated[Principal, Depends(require(Permission.AGENTS_RUN))]


class ProviderInfo(BaseModel):
    id: Provider
    label: str
    requires_api_key: bool
    requires_api_base: bool
    requires_api_version: bool
    model_hint: str


class ConfigIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    provider: Provider
    model: str = Field(min_length=1, max_length=200)
    api_key: str | None = Field(default=None, max_length=500)
    api_base: str | None = Field(default=None, max_length=500)
    api_version: str | None = Field(default=None, max_length=50)
    is_default: bool = False
    org_wide: bool = False
    fallback_config_ids: list[uuid.UUID] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_required(self) -> "ConfigIn":
        spec = PROVIDERS[self.provider]
        missing = [
            f
            for f, needed in (
                ("api_key", spec.requires_api_key),
                ("api_base", spec.requires_api_base),
                ("api_version", spec.requires_api_version),
            )
            if needed and not getattr(self, f)
        ]
        if missing:
            raise ValueError(f"{spec.label} requires: {', '.join(missing)}")
        return self


class ConfigOut(BaseModel):
    id: uuid.UUID
    name: str
    provider: Provider
    model: str
    api_base: str | None
    api_version: str | None
    api_key_preview: str | None
    is_default: bool
    org_wide: bool
    fallback_config_ids: list[str]


class TestResult(BaseModel):
    ok: bool
    latency_ms: int | None = None
    model: str | None = None
    error: str | None = None


def _out(c: LLMProviderConfig) -> ConfigOut:
    preview = mask_secret(decrypt_secret(c.encrypted_api_key)) if c.encrypted_api_key else None
    return ConfigOut(
        id=c.id,
        name=c.name,
        provider=Provider(c.provider),
        model=c.model,
        api_base=c.api_base,
        api_version=c.api_version,
        api_key_preview=preview,
        is_default=c.is_default,
        org_wide=c.owner_user_id is None,
        fallback_config_ids=c.extra.get("fallback_config_ids", []),
    )


async def _get_owned(
    session: SessionDep, principal: Principal, config_id: uuid.UUID, *, for_write: bool = True
) -> LLMProviderConfig:
    cfg = await session.get(LLMProviderConfig, config_id)
    if cfg is None or cfg.archived_at is not None:
        raise NotFound("Model config not found")
    if cfg.owner_user_id is None and for_write and not principal.has(Permission.LLM_CONFIGURE):
        raise PermissionDenied("Org-wide configs require llm:configure")
    if cfg.owner_user_id is not None and cfg.owner_user_id != principal.user_id:
        raise NotFound("Model config not found")
    return cfg


@router.get("/providers", response_model=list[ProviderInfo])
async def list_providers(_: CurrentPrincipal) -> list[ProviderInfo]:
    return [
        ProviderInfo(
            id=s.provider,
            label=s.label,
            requires_api_key=s.requires_api_key,
            requires_api_base=s.requires_api_base,
            requires_api_version=s.requires_api_version,
            model_hint=s.model_hint,
        )
        for s in PROVIDERS.values()
    ]


@router.get("/configs", response_model=list[ConfigOut])
async def list_configs(principal: RunAgents, session: SessionDep) -> list[ConfigOut]:
    return [_out(c) for c in await visible_configs(session, principal.user_id)]


@router.post("/configs", response_model=ConfigOut, status_code=status.HTTP_201_CREATED)
async def create_config(
    body: ConfigIn, principal: RunAgents, session: SessionDep, request: Request
) -> ConfigOut:
    if body.org_wide and not principal.has(Permission.LLM_CONFIGURE):
        raise PermissionDenied("Org-wide configs require llm:configure")
    owner = None if body.org_wide else principal.user_id
    if body.is_default:
        await clear_default(session, owner)
    cfg = LLMProviderConfig(
        owner_user_id=owner,
        name=body.name,
        provider=body.provider.value,
        model=body.model,
        api_base=body.api_base,
        api_version=body.api_version,
        encrypted_api_key=encrypt_secret(body.api_key) if body.api_key else None,
        is_default=body.is_default,
        extra={"fallback_config_ids": [str(f) for f in body.fallback_config_ids]},
    )
    session.add(cfg)
    await session.flush()
    await audit.record(
        session,
        actor_type="user",
        actor_id=str(principal.user_id),
        action="llm.config_created",
        resource_type="llm_config",
        resource_id=str(cfg.id),
        request_id=request.state.request_id,
        details={"provider": body.provider, "model": body.model, "org_wide": body.org_wide},
    )
    await session.commit()
    return _out(cfg)


@router.delete("/configs/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_config(
    config_id: uuid.UUID, principal: RunAgents, session: SessionDep, request: Request
) -> None:
    """Soft delete: past runs keep their link to the config; the secret is destroyed."""
    cfg = await _get_owned(session, principal, config_id)
    cfg.archived_at = datetime.now(UTC)
    cfg.encrypted_api_key = None
    cfg.is_default = False
    await audit.record(
        session,
        actor_type="user",
        actor_id=str(principal.user_id),
        action="llm.config_archived",
        resource_type="llm_config",
        resource_id=str(config_id),
        request_id=request.state.request_id,
        details={"provider": cfg.provider, "model": cfg.model},
    )
    await session.commit()


@router.post("/configs/{config_id}/test", response_model=TestResult)
async def test_config(config_id: uuid.UUID, principal: RunAgents, session: SessionDep) -> TestResult:
    cfg = await _get_owned(session, principal, config_id, for_write=False)
    try:
        res = await gateway.chat(
            [to_resolved(cfg)],
            [{"role": "user", "content": "Reply with the single word: ok"}],
            max_tokens=5,
            timeout_s=30,
            max_retries=0,
            name="llm.connection_test",
        )
    except Exception as e:
        return TestResult(ok=False, error=str(e)[:500])
    return TestResult(ok=True, latency_ms=res.latency_ms, model=res.model)
