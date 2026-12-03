"""Replays answers produced outside the pipeline (e.g. by a Claude Code agent session).

The answers file maps each unit's provision path (the ``Provision:`` line of the rendered user
prompt) to the JSON answer for that prompt, or to a list of answers: the first is returned
for the first call, the next for the feedback retry, and so on (the retry answer was written
by the same agent after receiving the pipeline's exact feedback). The replayed answers go
through exactly the same validation, quote checks, uids, cache and graph writes as live API
answers; only the call is replaced. When the answers run out, the last one is repeated, so an
answer that stays invalid ends as a failed unit, which is the honest outcome.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from compliance_graph.providers.base import Message, ProviderError

# Extraction prompts are keyed by their provision path, judging tasks by an "Item:" key.
_PATH_LINE = re.compile(r"^(?:Item|Provision): (.+)$", re.MULTILINE)


class ReplayProvider:
    schema_in_prompt = False

    def __init__(self, answers: dict[str, Any], name: str, model: str) -> None:
        self.name = name
        self.model = model
        self._answers = answers
        self._calls: dict[str, int] = {}

    @classmethod
    def from_file(cls, path: Path, name: str, model: str) -> ReplayProvider:
        answers = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(answers, dict):
            raise ProviderError(f"{path} must map provision paths to answers")
        return cls(answers, name=name, model=model)

    def complete_json(self, system: str, messages: list[Message], schema: dict[str, Any]) -> str:
        match = _PATH_LINE.search(messages[0].content)
        if match is None:
            raise ProviderError("Prompt has no 'Item:'/'Provision:' line to look the answer up by.")
        path = match.group(1).strip()
        if path not in self._answers:
            raise ProviderError(f"No replayed answer for {path!r}")
        attempts = self._answers[path]
        if not isinstance(attempts, list) or not attempts:
            attempts = [attempts]
        # The first message of a conversation is the initial prompt: restart the sequence.
        n = self._calls[path] = self._calls.get(path, -1) + 1 if len(messages) > 1 else 0
        answer = attempts[min(n, len(attempts) - 1)]
        return answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
