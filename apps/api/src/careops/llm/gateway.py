"""Provider-agnostic LLM gateway on top of LiteLLM.

Responsibilities: retries with backoff for transient faults, fallback to secondary models,
per-call timeouts, token/cost/latency accounting and Langfuse generation spans.
"""

import time
from dataclasses import dataclass, field
from typing import Any

from careops.core.logging import get_logger
from careops.core.tracing import observation
from careops.llm.providers import Provider, litellm_model_name

log = get_logger(__name__)


@dataclass(frozen=True)
class ResolvedModel:
    provider: Provider
    model: str
    api_key: str | None = None
    api_base: str | None = None
    api_version: str | None = None
    config_id: str | None = None

    @property
    def litellm_model(self) -> str:
        return litellm_model_name(self.provider, self.model)


@dataclass
class LLMResult:
    message: dict[str, Any]
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    latency_ms: int
    attempts: int
    fallback_used: bool = False
    tool_calls: list[dict[str, Any]] = field(default_factory=list)

    @property
    def content(self) -> str:
        return self.message.get("content") or ""


class LLMError(RuntimeError):
    pass


def _litellm() -> Any:
    import litellm  # imported lazily: litellm import is slow (~20s cold)

    litellm.drop_params = True  # ignore params a provider does not support
    return litellm


def _transient_errors(litellm: Any) -> tuple[type[BaseException], ...]:
    return (
        litellm.RateLimitError,
        litellm.APIConnectionError,
        litellm.Timeout,
        litellm.ServiceUnavailableError,
        litellm.InternalServerError,
    )


def _compute_cost(litellm: Any, response: Any) -> float:
    try:
        return float(litellm.completion_cost(completion_response=response) or 0.0)
    except Exception:
        return 0.0  # unknown pricing (e.g. local Ollama models) => treat as free


async def chat(
    models: list[ResolvedModel],
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    temperature: float = 0.1,
    max_tokens: int | None = None,
    timeout_s: float = 120.0,
    max_retries: int = 2,
    name: str = "llm.chat",
    response_format: dict[str, Any] | None = None,
) -> LLMResult:
    """Call the first model; on persistent transient failure fall back to the next one."""
    if not models:
        raise LLMError("No LLM configured. Add a provider in Settings → Models.")
    litellm = _litellm()
    transient = _transient_errors(litellm)
    last_error: BaseException | None = None
    attempts = 0

    for idx, m in enumerate(models):
        for attempt in range(max_retries + 1):
            attempts += 1
            started = time.perf_counter()
            with observation(
                name,
                as_type="generation",
                model=m.litellm_model,
                input=messages,
                model_parameters={"temperature": temperature, "max_tokens": max_tokens},
                metadata={
                    "attempt": attempt + 1,
                    "fallback_index": idx,
                    "tools": [t["function"]["name"] for t in tools or []],
                },
            ) as gen:
                try:
                    response = await litellm.acompletion(
                        model=m.litellm_model,
                        messages=messages,
                        tools=tools or None,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        timeout=timeout_s,
                        api_key=m.api_key,
                        api_base=m.api_base,
                        api_version=m.api_version,
                        response_format=response_format,
                        num_retries=0,
                    )
                except transient as e:
                    last_error = e
                    gen.update(level="WARNING", status_message=f"{type(e).__name__}: {e}")
                    log.warning(
                        "llm.transient_error", model=m.litellm_model, attempt=attempt + 1, error=str(e)
                    )
                    await _backoff(attempt)
                    continue
                except Exception as e:
                    gen.update(level="ERROR", status_message=f"{type(e).__name__}: {e}")
                    # Non-transient (auth, bad request): try the next model, don't retry this one.
                    last_error = e
                    log.error("llm.error", model=m.litellm_model, error=str(e))
                    break

                latency_ms = int((time.perf_counter() - started) * 1000)
                choice = response.choices[0].message
                msg = choice.model_dump(exclude_none=True) if hasattr(choice, "model_dump") else dict(choice)
                usage = getattr(response, "usage", None)
                pt = int(getattr(usage, "prompt_tokens", 0) or 0)
                ct = int(getattr(usage, "completion_tokens", 0) or 0)
                cost = _compute_cost(litellm, response)
                gen.update(
                    output=msg,
                    usage_details={"input": pt, "output": ct},
                    cost_details={"total": cost},
                )
                return LLMResult(
                    message=msg,
                    model=m.litellm_model,
                    prompt_tokens=pt,
                    completion_tokens=ct,
                    cost_usd=cost,
                    latency_ms=latency_ms,
                    attempts=attempts,
                    fallback_used=idx > 0,
                    tool_calls=msg.get("tool_calls") or [],
                )
    raise LLMError(f"All models failed after {attempts} attempts: {last_error}") from last_error


async def _backoff(attempt: int) -> None:
    import asyncio
    import random

    await asyncio.sleep(min(8.0, 0.5 * 2**attempt) + random.uniform(0, 0.25))  # noqa: S311
