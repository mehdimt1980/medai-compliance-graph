"""Deterministic provider for tests and offline demos."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from compliance_graph.providers.base import Message


class FakeProvider:
    """Returns scripted responses in order, or computes them from the conversation.

    Records every call so tests can assert on prompts and retry messages.
    """

    name = "fake"
    schema_in_prompt = False

    def __init__(
        self,
        responses: Iterable[str] | None = None,
        respond: Callable[[str, list[Message]], str] | None = None,
        model: str = "fake-model",
    ) -> None:
        if (responses is None) == (respond is None):
            raise ValueError("Pass exactly one of `responses` or `respond`.")
        self.model = model
        self._responses = list(responses) if responses is not None else None
        self._respond = respond
        self.calls: list[tuple[str, list[Message], dict[str, Any]]] = []

    def complete_json(self, system: str, messages: list[Message], schema: dict[str, Any]) -> str:
        self.calls.append((system, list(messages), schema))
        if self._respond is not None:
            return self._respond(system, messages)
        assert self._responses is not None
        if not self._responses:
            raise AssertionError("FakeProvider ran out of scripted responses.")
        return self._responses.pop(0)
