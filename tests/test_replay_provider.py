import json

import pytest

from compliance_graph.providers.base import Message, ProviderError
from compliance_graph.providers.replay_provider import ReplayProvider


def prompt(path: str) -> list[Message]:
    return [Message(role="user", content=f"Regulation: X\nProvision: {path}\n\nText")]


def test_replays_answer_by_provision_path(tmp_path) -> None:
    file = tmp_path / "answers.json"
    file.write_text(json.dumps({"Art. 9(1)": {"requirements": []}}), encoding="utf-8")
    provider = ReplayProvider.from_file(file, name="claude-code-agent", model="m")
    assert json.loads(provider.complete_json("s", prompt("Art. 9(1)"), {})) == {"requirements": []}
    assert (provider.name, provider.model) == ("claude-code-agent", "m")


def test_list_of_answers_is_replayed_in_order_across_retries() -> None:
    provider = ReplayProvider({"Art. 9(1)": ["first", "second"]}, name="n", model="m")
    first = prompt("Art. 9(1)")
    retry = [*first, Message("assistant", "first"), Message("user", "feedback")]
    assert provider.complete_json("s", first, {}) == "first"
    assert provider.complete_json("s", retry, {}) == "second"
    assert provider.complete_json("s", [*retry, *retry[1:]], {}) == "second"  # repeats last
    assert provider.complete_json("s", first, {}) == "first"  # a new run starts over


def test_missing_answer_fails_loudly() -> None:
    provider = ReplayProvider({}, name="n", model="m")
    with pytest.raises(ProviderError, match="No replayed answer"):
        provider.complete_json("s", prompt("Art. 9(2)"), {})
