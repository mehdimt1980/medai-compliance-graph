"""Hosted backend: OpenAI Chat Completions with JSON-schema structured output."""

from __future__ import annotations

import re
from typing import Any

from compliance_graph.providers.base import Message, ProviderError


def _schema_name(schema: dict[str, Any]) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", str(schema.get("title") or "answer"))[:64]


class OpenAIProvider:
    name = "openai"
    schema_in_prompt = False

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        max_tokens: int = 8192,
        timeout_s: float = 300.0,
        client: Any | None = None,
    ) -> None:
        import openai

        self.model = model
        self.max_tokens = max_tokens
        self._errors = openai.APIError
        if client is None:
            if not api_key:
                raise ProviderError("OPENAI_API_KEY is not set. Add it to .env.")
            client = openai.OpenAI(api_key=api_key, timeout=timeout_s, max_retries=2)
        self._client = client

    def complete_json(self, system: str, messages: list[Message], schema: dict[str, Any]) -> str:
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                max_completion_tokens=self.max_tokens,
                messages=[{"role": "system", "content": system}]
                + [{"role": m.role, "content": m.content} for m in messages],
                # Not strict: our schemas have optional fields with defaults, which strict mode
                # rejects. Pydantic validation (and one feedback retry) enforces the schema.
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": _schema_name(schema),
                        "schema": schema,
                        "strict": False,
                    },
                },
            )
        except self._errors as exc:
            raise ProviderError(f"OpenAI API error: {exc}") from exc
        choice = response.choices[0]
        if choice.finish_reason == "length":
            raise ProviderError("Response truncated at max tokens; raise CGRAPH_MAX_TOKENS.")
        if not choice.message.content:
            raise ProviderError(f"OpenAI returned no content (finish: {choice.finish_reason}).")
        return choice.message.content
