"""Provider abstraction: every backend turns a chat + JSON schema into a raw JSON string.

Backends do *not* validate against Pydantic; that is ``llm.call_structured``'s job, so
validation and retry behave identically regardless of where the model runs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant"]
    content: str


class ProviderError(RuntimeError):
    """The backend could not produce a response (network, auth, API error, truncation)."""


@runtime_checkable
class LLMProvider(Protocol):
    name: str
    model: str
    #: Whether the JSON schema must also be shown in the prompt. Backends that enforce the
    #: schema without exposing field descriptions to the model (Ollama grammars) need this.
    schema_in_prompt: bool

    def complete_json(self, system: str, messages: list[Message], schema: dict[str, Any]) -> str:
        """Return the model's answer as a JSON string intended to match ``schema``."""
        ...
