"""Schema-validated LLM calls with feedback retries.

A caller provides a system prompt, a user prompt and a Pydantic model. The answer is parsed and
validated; an optional ``check`` callback adds semantic errors Pydantic cannot express (for
example "the quote is not a verbatim substring of the provision"). Any error is fed back to the
model for another attempt; when the budget is exhausted, ``StructuredOutputError`` is raised.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ValidationError

from compliance_graph import prompts
from compliance_graph.providers.base import LLMProvider, Message

T = TypeVar("T", bound=BaseModel)

_MAX_ERRORS_IN_FEEDBACK = 15


@dataclass(frozen=True)
class AttemptRecord:
    raw: str
    error: str | None
    latency_s: float


class StructuredOutputError(RuntimeError):
    """The model did not produce a valid answer within the allowed attempts."""

    def __init__(self, message: str, attempts: list[AttemptRecord]) -> None:
        super().__init__(message)
        self.attempts = attempts


@dataclass
class StructuredResult(Generic[T]):
    value: T
    attempts: list[AttemptRecord]

    @property
    def latency_s(self) -> float:
        return sum(a.latency_s for a in self.attempts)


def inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Resolve ``$ref``/``$defs`` so backends get one self-contained schema."""
    defs = schema.get("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                target = defs[node["$ref"].rsplit("/", 1)[-1]]
                merged = {**target, **{k: v for k, v in node.items() if k != "$ref"}}
                return resolve(merged)
            return {k: resolve(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    return resolve(schema)


def model_schema(model: type[BaseModel]) -> dict[str, Any]:
    return inline_refs(model.model_json_schema())


def format_validation_error(exc: ValidationError) -> str:
    lines = []
    for err in exc.errors()[:_MAX_ERRORS_IN_FEEDBACK]:
        loc = ".".join(str(p) for p in err["loc"]) or "(root)"
        lines.append(f"- {loc}: {err['msg']}")
    remaining = exc.error_count() - _MAX_ERRORS_IN_FEEDBACK
    if remaining > 0:
        lines.append(f"- ... and {remaining} more errors")
    return "\n".join(lines)


def _without_titles(node: Any) -> Any:
    if isinstance(node, dict):
        return {
            k: _without_titles(v)
            for k, v in node.items()
            if not (k == "title" and isinstance(v, str))
        }
    if isinstance(node, list):
        return [_without_titles(v) for v in node]
    return node


def call_structured(
    provider: LLMProvider,
    system: str,
    user: str,
    model: type[T],
    *,
    max_retries: int = 1,
    check: Callable[[T], list[str]] | None = None,
) -> StructuredResult[T]:
    schema = model_schema(model)
    if provider.schema_in_prompt:
        schema_json = json.dumps(_without_titles(schema), ensure_ascii=False, separators=(",", ":"))
        user = f"{user}\n\n{prompts.render('schema_section', schema=schema_json)}"
    messages = [Message(role="user", content=user)]
    attempts: list[AttemptRecord] = []

    for _ in range(max_retries + 1):
        start = time.perf_counter()
        raw = provider.complete_json(system, messages, schema)
        latency = time.perf_counter() - start
        try:
            value = model.model_validate_json(raw)
        except ValidationError as exc:
            feedback = format_validation_error(exc)
        else:
            problems = check(value) if check else []
            if not problems:
                attempts.append(AttemptRecord(raw=raw, error=None, latency_s=latency))
                return StructuredResult(value=value, attempts=attempts)
            feedback = "\n".join(f"- {p}" for p in problems[:_MAX_ERRORS_IN_FEEDBACK])

        attempts.append(AttemptRecord(raw=raw, error=feedback, latency_s=latency))
        messages = [
            *messages,
            Message(role="assistant", content=raw),
            Message(role="user", content=prompts.render("retry_feedback", errors=feedback)),
        ]

    raise StructuredOutputError(
        f"No valid {model.__name__} after {len(attempts)} attempt(s). "
        f"Last errors:\n{attempts[-1].error}",
        attempts,
    )
