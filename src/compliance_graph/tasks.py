"""Generic runner for validated LLM judging tasks (evidence linking, contradiction checks).

Each task has a key, a rendered system/user prompt (the user prompt carries an ``Item: <key>``
line so answers produced outside the CLI can be replayed), a Pydantic answer model and a
semantic check. Answers go through ``call_structured`` (validate, retry once with the error,
fail loudly) and are cached per backend model and prompt hash.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ValidationError

from compliance_graph import prompts
from compliance_graph.llm import StructuredOutputError, call_structured, format_validation_error
from compliance_graph.providers.base import LLMProvider, ProviderError

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class Task(Generic[T]):
    key: str
    system: str
    user: str
    model: type[T]
    check: Callable[[T], list[str]]


@dataclass
class TaskOutcome(Generic[T]):
    key: str
    value: T | None
    attempts: int
    cached: bool
    first_attempt_valid: bool
    error: str | None = None


def item_line(key: str) -> str:
    return f"Item: {key}"


def _cache_path(cache_dir: Path, namespace: str, model: str, task: Task) -> Path:
    digest = hashlib.sha256("|".join([model, task.system, task.user]).encode()).hexdigest()
    return cache_dir / namespace / f"{digest}.json"


def run_tasks(
    tasks: Iterable[Task[T]],
    provider: LLMProvider,
    cache_dir: Path,
    namespace: str,
    *,
    max_retries: int = 1,
    force: bool = False,
    on_done: Callable[[TaskOutcome[T]], None] | None = None,
) -> list[TaskOutcome[T]]:
    outcomes: list[TaskOutcome[T]] = []
    for task in tasks:
        path = _cache_path(cache_dir, namespace, provider.model, task)
        outcome: TaskOutcome[T]
        try:
            if path.exists() and not force:
                cached = json.loads(path.read_text(encoding="utf-8"))
                value = task.model.model_validate(cached["value"])
                if task.check(value):
                    raise StructuredOutputError("cached answer no longer passes the check", [])
                outcome = TaskOutcome(task.key, value, cached["attempts"], True, cached["first"])
            else:
                result = call_structured(
                    provider,
                    task.system,
                    task.user,
                    task.model,
                    max_retries=max_retries,
                    check=task.check,
                )
                first_ok = result.attempts[0].error is None
                outcome = TaskOutcome(task.key, result.value, len(result.attempts), False, first_ok)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    json.dumps(
                        {
                            "value": result.value.model_dump(),
                            "attempts": outcome.attempts,
                            "first": first_ok,
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
        except (StructuredOutputError, ProviderError) as exc:
            attempts = len(getattr(exc, "attempts", []))
            outcome = TaskOutcome(task.key, None, attempts, False, False, str(exc))
        outcomes.append(outcome)
        if on_done is not None:
            on_done(outcome)
    return outcomes


def export_tasks(tasks: Iterable[Task], path: Path) -> int:
    n = 0
    with path.open("w", encoding="utf-8") as fh:
        for task in tasks:
            row = {"key": task.key, "system": task.system, "user": task.user}
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
    return n


def check_answers(tasks: Iterable[Task], answers: dict[str, Any]) -> dict[str, str | None]:
    """Retry feedback per task key (None when the latest answer passes; missing keys included)."""
    feedback: dict[str, str | None] = {}
    for task in tasks:
        if task.key not in answers:
            feedback[task.key] = "missing"
            continue
        value = answers[task.key]
        latest = value[-1] if isinstance(value, list) else value
        raw = latest if isinstance(latest, str) else json.dumps(latest, ensure_ascii=False)
        try:
            parsed = task.model.model_validate_json(raw)
        except ValidationError as exc:
            errors = format_validation_error(exc)
        else:
            errors = "\n".join(f"- {p}" for p in task.check(parsed))
        feedback[task.key] = prompts.render("retry_feedback", errors=errors) if errors else None
    return feedback
