"""Catalog of supported LLM providers and how they map onto LiteLLM."""

from dataclasses import dataclass
from enum import StrEnum


class Provider(StrEnum):
    OPENAI = "openai"
    AZURE_OPENAI = "azure"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    OLLAMA = "ollama"


@dataclass(frozen=True)
class ProviderSpec:
    provider: Provider
    label: str
    litellm_prefix: str
    requires_api_key: bool
    requires_api_base: bool
    requires_api_version: bool
    model_hint: str


PROVIDERS: dict[Provider, ProviderSpec] = {
    Provider.OPENAI: ProviderSpec(
        Provider.OPENAI, "OpenAI", "openai", True, False, False, "e.g. gpt-4.1-mini"
    ),
    Provider.AZURE_OPENAI: ProviderSpec(
        Provider.AZURE_OPENAI, "Azure OpenAI", "azure", True, True, True, "your deployment name"
    ),
    Provider.ANTHROPIC: ProviderSpec(
        Provider.ANTHROPIC, "Anthropic", "anthropic", True, False, False, "e.g. claude-sonnet-4-5"
    ),
    Provider.GEMINI: ProviderSpec(
        Provider.GEMINI, "Google Gemini", "gemini", True, False, False, "e.g. gemini-2.5-flash"
    ),
    # ollama_chat uses Ollama's /api/chat endpoint, which supports tool calling.
    Provider.OLLAMA: ProviderSpec(
        Provider.OLLAMA, "Ollama (local)", "ollama_chat", False, True, False, "e.g. qwen2.5:14b"
    ),
}


def litellm_model_name(provider: Provider, model: str) -> str:
    return f"{PROVIDERS[provider].litellm_prefix}/{model}"
