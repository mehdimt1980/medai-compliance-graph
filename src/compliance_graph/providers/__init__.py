"""LLM backends behind one ``LLMProvider`` protocol."""

from __future__ import annotations

from compliance_graph.config import Settings
from compliance_graph.providers.base import LLMProvider, Message, ProviderError

__all__ = ["LLMProvider", "Message", "ProviderError", "make_provider"]


def make_provider(settings: Settings, name: str | None = None) -> LLMProvider:
    name = name or settings.provider
    if name == "anthropic":
        from compliance_graph.providers.anthropic_provider import AnthropicProvider

        return AnthropicProvider(
            model=settings.anthropic_model,
            api_key=settings.anthropic_api_key,
            max_tokens=settings.max_tokens,
            timeout_s=settings.request_timeout_s,
        )
    if name == "ollama":
        from compliance_graph.providers.ollama_provider import OllamaProvider

        return OllamaProvider(
            model=settings.ollama_model,
            base_url=settings.ollama_base_url,
            timeout_s=settings.request_timeout_s,
        )
    if name == "openai":
        from compliance_graph.providers.openai_provider import OpenAIProvider

        return OpenAIProvider(
            model=settings.openai_model,
            api_key=settings.openai_api_key,
            max_tokens=settings.max_tokens,
            timeout_s=settings.request_timeout_s,
        )
    raise ProviderError(f"Unknown provider {name!r}; use 'anthropic', 'openai' or 'ollama'.")
