"""Hosted backend: Anthropic Messages API with native JSON-schema structured output."""

from __future__ import annotations

from typing import Any

import anthropic

from compliance_graph.providers.base import Message, ProviderError

# Constraints the structured-output endpoint may not enforce. They are stripped from the schema
# sent to the API; Pydantic still enforces them when the response is validated.
_UNSUPPORTED_KEYWORDS = frozenset({"minLength", "maxLength", "pattern", "minItems", "maxItems"})


def strip_unsupported_keywords(node: Any) -> Any:
    if isinstance(node, dict):
        return {
            k: strip_unsupported_keywords(v)
            for k, v in node.items()
            if k not in _UNSUPPORTED_KEYWORDS
        }
    if isinstance(node, list):
        return [strip_unsupported_keywords(v) for v in node]
    return node


class AnthropicProvider:
    name = "anthropic"
    schema_in_prompt = False

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        max_tokens: int = 8192,
        timeout_s: float = 300.0,
        client: Any | None = None,
    ) -> None:
        self.model = model
        self.max_tokens = max_tokens
        if client is None:
            if not api_key:
                raise ProviderError(
                    "ANTHROPIC_API_KEY is not set. Add it to .env or use --provider ollama."
                )
            client = anthropic.Anthropic(api_key=api_key, timeout=timeout_s, max_retries=2)
        self._client = client

    def complete_json(self, system: str, messages: list[Message], schema: dict[str, Any]) -> str:
        try:
            response = self._client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=system,
                messages=[{"role": m.role, "content": m.content} for m in messages],
                output_config={
                    "format": {"type": "json_schema", "schema": strip_unsupported_keywords(schema)}
                },
            )
        except anthropic.APIError as exc:
            raise ProviderError(f"Anthropic API error: {exc}") from exc

        if getattr(response, "stop_reason", None) == "max_tokens":
            raise ProviderError("Response truncated at max_tokens; raise CGRAPH_MAX_TOKENS.")
        texts = [block.text for block in response.content if block.type == "text"]
        if not texts:
            raise ProviderError("Anthropic response contained no text block.")
        return "".join(texts)
