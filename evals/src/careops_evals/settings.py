from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

EVALS_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = EVALS_ROOT.parent


class EvalSettings(BaseSettings):
    """Everything is a connector: the API, the model under test and the judge are all reached over HTTP."""

    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", EVALS_ROOT / ".env"), env_prefix="EVALS_", extra="ignore"
    )

    api_url: str = "http://127.0.0.1:8000/api/v1"
    demo_password: SecretStr = Field(
        validation_alias=AliasChoices("EVALS_DEMO_PASSWORD", "DEMO_PASSWORD", "BOOTSTRAP_ADMIN_PASSWORD")
    )
    approver_email: str = "opsmanager@careops.local"

    # System under test: the model config the evaluator registers for each persona.
    sut_provider: str = "ollama"
    sut_model: str = "qwen3:8b"
    sut_api_base: str = Field(
        default="http://127.0.0.1:11434",
        validation_alias=AliasChoices("EVALS_SUT_API_BASE", "OLLAMA_BASE_URL"),
    )
    sut_api_key: SecretStr | None = None

    # LLM judge (only used when judged metrics are enabled).
    judge_provider: str = "ollama"  # ollama | litellm
    judge_model: str = "qwen3:8b"
    judge_base_url: str = Field(
        default="http://127.0.0.1:11434",
        validation_alias=AliasChoices("EVALS_JUDGE_BASE_URL", "OLLAMA_BASE_URL"),
    )
    judge_api_key: SecretStr | None = None

    # Minimum gap between LLM-bound calls (agent runs and judge calls) to avoid saturating a local GPU.
    pace_seconds: float = 20.0
    run_timeout_seconds: float = 900.0
    poll_seconds: float = 2.0

    reports_dir: Path = EVALS_ROOT / "reports"
    datasets_dir: Path = EVALS_ROOT / "datasets"

    langfuse_host: str | None = Field(default=None, validation_alias=AliasChoices("LANGFUSE_HOST"))
    langfuse_public_key: str | None = Field(
        default=None, validation_alias=AliasChoices("LANGFUSE_PUBLIC_KEY")
    )
    langfuse_secret_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("LANGFUSE_SECRET_KEY")
    )

    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_host and self.langfuse_public_key and self.langfuse_secret_key)


@lru_cache
def get_settings() -> EvalSettings:
    return EvalSettings()  # type: ignore[call-arg]
