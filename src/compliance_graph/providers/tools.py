"""Tool-calling chat for the agent, behind one provider-neutral interface.

Messages use Anthropic-style content blocks in both directions:
``{"role": "user"|"assistant", "content": [{"type": "text"|"tool_use"|"tool_result", ...}]}``.
Adapters translate them for each backend.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from compliance_graph.providers.base import ProviderError


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ToolTurn:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)

    def as_message(self) -> dict[str, Any]:
        content: list[dict[str, Any]] = []
        if self.text:
            content.append({"type": "text", "text": self.text})
        content += [
            {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
            for c in self.tool_calls
        ]
        return {"role": "assistant", "content": content}


class ToolProvider(Protocol):
    name: str
    model: str

    def complete_tools(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ToolTurn: ...


class AnthropicToolProvider:
    name = "anthropic"

    def __init__(self, model: str, api_key: str | None, max_tokens: int = 4096, client=None):
        import anthropic

        self.model = model
        self.max_tokens = max_tokens
        if client is None:
            if not api_key:
                raise ProviderError("ANTHROPIC_API_KEY is not set.")
            client = anthropic.Anthropic(api_key=api_key, max_retries=2)
        self._client = client
        self._errors = anthropic.APIError

    def complete_tools(self, system, messages, tools) -> ToolTurn:
        try:
            response = self._client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=system,
                messages=messages,
                tools=tools,
            )
        except self._errors as exc:
            raise ProviderError(f"Anthropic API error: {exc}") from exc
        turn = ToolTurn()
        for block in response.content:
            if block.type == "text":
                turn.text += block.text
            elif block.type == "tool_use":
                turn.tool_calls.append(ToolCall(block.id, block.name, dict(block.input)))
        return turn


class OllamaToolProvider:
    name = "ollama"

    def __init__(self, model: str, base_url: str, timeout_s: float = 300.0, transport=None):
        self.model = model
        self._client = httpx.Client(base_url=base_url, timeout=timeout_s, transport=transport)

    @staticmethod
    def _to_ollama(system: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = [{"role": "system", "content": system}]
        for m in messages:
            texts = [b["text"] for b in m["content"] if b["type"] == "text"]
            if m["role"] == "assistant":
                calls = [
                    {"function": {"name": b["name"], "arguments": b["input"]}}
                    for b in m["content"]
                    if b["type"] == "tool_use"
                ]
                out.append({"role": "assistant", "content": "\n".join(texts), "tool_calls": calls})
            else:
                for b in m["content"]:
                    if b["type"] == "tool_result":
                        out.append({"role": "tool", "content": b["content"]})
                if texts:
                    out.append({"role": "user", "content": "\n".join(texts)})
        return out

    def complete_tools(self, system, messages, tools) -> ToolTurn:
        payload = {
            "model": self.model,
            "messages": self._to_ollama(system, messages),
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t["description"],
                        "parameters": t["input_schema"],
                    },
                }
                for t in tools
            ],
            "stream": False,
            "options": {"temperature": 0.0},
        }
        try:
            response = self._client.post("/api/chat", json=payload)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderError(f"Ollama request failed: {exc}") from exc
        message = response.json().get("message", {})
        calls = []
        for call in message.get("tool_calls") or []:
            fn = call.get("function", {})
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                args = json.loads(args)
            calls.append(ToolCall(f"call_{uuid.uuid4().hex[:8]}", fn.get("name", ""), args))
        return ToolTurn(text=message.get("content") or "", tool_calls=calls)


class OpenAIToolProvider:
    """OpenAI Responses API (function tools are not available with reasoning models on Chat
    Completions)."""

    name = "openai"

    def __init__(self, model: str, api_key: str | None, max_tokens: int = 4096, client=None):
        import openai

        self.model = model
        self.max_tokens = max_tokens
        self._errors = openai.APIError
        if client is None:
            if not api_key:
                raise ProviderError("OPENAI_API_KEY is not set.")
            client = openai.OpenAI(api_key=api_key, max_retries=2)
        self._client = client

    @staticmethod
    def to_input(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for m in messages:
            for b in m["content"]:
                if b["type"] == "text":
                    items.append({"role": m["role"], "content": b["text"]})
                elif b["type"] == "tool_use":
                    items.append(
                        {
                            "type": "function_call",
                            "call_id": b["id"],
                            "name": b["name"],
                            "arguments": json.dumps(b["input"], ensure_ascii=False),
                        }
                    )
                elif b["type"] == "tool_result":
                    items.append(
                        {
                            "type": "function_call_output",
                            "call_id": b["tool_use_id"],
                            "output": b["content"],
                        }
                    )
        return items

    def complete_tools(self, system, messages, tools) -> ToolTurn:
        try:
            response = self._client.responses.create(
                model=self.model,
                instructions=system,
                input=self.to_input(messages),
                tools=[
                    {
                        "type": "function",
                        "name": t["name"],
                        "description": t["description"],
                        "parameters": t["input_schema"],
                        "strict": False,
                    }
                    for t in tools
                ],
                max_output_tokens=self.max_tokens,
            )
        except self._errors as exc:
            raise ProviderError(f"OpenAI API error: {exc}") from exc
        turn = ToolTurn()
        for item in response.output:
            if item.type == "function_call":
                try:
                    args = json.loads(item.arguments or "{}")
                except json.JSONDecodeError:
                    args = {"_unparseable_arguments": item.arguments}
                turn.tool_calls.append(ToolCall(item.call_id, item.name, args))
            elif item.type == "message":
                turn.text += "".join(
                    getattr(c, "text", "") for c in item.content if getattr(c, "text", None)
                )
        return turn


class FakeToolProvider:
    """Scripted turns for tests: ``respond(messages) -> ToolTurn``."""

    name = "fake"

    def __init__(self, respond: Callable[[list[dict[str, Any]]], ToolTurn], model="fake-model"):
        self.model = model
        self._respond = respond
        self.calls: list[list[dict[str, Any]]] = []

    def complete_tools(self, system, messages, tools) -> ToolTurn:
        self.calls.append([dict(m) for m in messages])
        return self._respond(messages)


def make_tool_provider(settings, name: str | None = None) -> ToolProvider:
    name = name or settings.provider
    if name == "anthropic":
        return AnthropicToolProvider(settings.anthropic_model, settings.anthropic_api_key)
    if name == "ollama":
        return OllamaToolProvider(settings.ollama_model, settings.ollama_base_url)
    if name == "openai":
        return OpenAIToolProvider(settings.openai_model, settings.openai_api_key)
    raise ProviderError(f"Unknown provider {name!r}")
