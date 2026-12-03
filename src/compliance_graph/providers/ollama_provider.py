"""Local backend: Ollama chat API with a JSON-schema ``format``."""

from __future__ import annotations

from typing import Any

import httpx

from compliance_graph.providers.base import Message, ProviderError


class OllamaProvider:
    name = "ollama"
    schema_in_prompt = True

    def __init__(
        self,
        model: str,
        base_url: str = "http://localhost:11434",
        temperature: float = 0.0,
        num_ctx: int = 16384,
        timeout_s: float = 300.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        self.temperature = temperature
        self.num_ctx = num_ctx
        self._client = httpx.Client(base_url=base_url, timeout=timeout_s, transport=transport)

    def complete_json(self, system: str, messages: list[Message], schema: dict[str, Any]) -> str:
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}]
            + [{"role": m.role, "content": m.content} for m in messages],
            "format": schema,
            "stream": False,
            "think": False,
            "options": {"temperature": self.temperature, "num_ctx": self.num_ctx},
        }
        try:
            response = self._client.post("/api/chat", json=payload)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderError(f"Ollama request failed: {exc}") from exc
        data = response.json()
        content = data.get("message", {}).get("content")
        if not content:
            raise ProviderError(f"Ollama returned no content: {data!r:.300}")
        if data.get("done_reason") == "length":
            raise ProviderError("Ollama output truncated (done_reason=length).")
        return content
