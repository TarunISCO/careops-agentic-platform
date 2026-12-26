from typing import Any

from deepeval.models import DeepEvalBaseLLM, LiteLLMModel, OllamaModel

from careops_evals.pacing import pacer
from careops_evals.settings import EvalSettings


class _PacedMixin:
    """Every judge call (GEval steps/scoring, faithfulness claims/verdicts...) waits its turn."""

    def generate(self, *args: Any, **kwargs: Any) -> Any:
        p = pacer()
        p.wait()
        try:
            return super().generate(*args, **kwargs)  # type: ignore[misc]
        finally:
            p.done()

    async def a_generate(self, *args: Any, **kwargs: Any) -> Any:
        p = pacer()
        await p.a_wait()
        try:
            return await super().a_generate(*args, **kwargs)  # type: ignore[misc]
        finally:
            p.done()


class PacedOllamaModel(_PacedMixin, OllamaModel):
    pass


class PacedLiteLLMModel(_PacedMixin, LiteLLMModel):
    pass


def build_judge(s: EvalSettings) -> DeepEvalBaseLLM:
    if s.judge_provider == "ollama":
        return PacedOllamaModel(model=s.judge_model, base_url=s.judge_base_url, temperature=0)
    if s.judge_provider == "litellm":
        key = s.judge_api_key.get_secret_value() if s.judge_api_key else None
        return PacedLiteLLMModel(model=s.judge_model, api_key=key, base_url=s.judge_base_url, temperature=0)
    raise ValueError(f"Unsupported judge provider '{s.judge_provider}' (use 'ollama' or 'litellm')")
