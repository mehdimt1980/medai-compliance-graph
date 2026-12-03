import io

import pytest
from rich.console import Console

from compliance_graph.review.session import default_reviewer, render_item, run_review
from compliance_graph.review.store import RequirementEdit, ReviewError, ReviewItem


def item(uid: str, quote: str = "shall be established") -> ReviewItem:
    return ReviewItem(
        uid=uid,
        regulation="AI Act",
        unit_path="Art. 9(1)",
        quoted_path="Art. 9(1)",
        unit_uid="x/art_9.par_1",
        unit_provision_uid="x/art_9.par_1",
        unit_text="A risk management system shall be established.",
        statement="The provider shall establish a risk management system.",
        actor="provider",
        actor_explicit=False,
        modality="shall",
        source_quote=quote,
        references=[],
        model="fake-model",
    )


class RecordingBackend:
    def __init__(self, fail_edit: bool = False) -> None:
        self.decisions: list[tuple[str, str, str | None]] = []
        self.edits: list[tuple[str, RequirementEdit]] = []
        self.fail_edit = fail_edit

    def decide(self, item, decision, note):
        self.decisions.append((item.uid, decision, note))

    def edit(self, item, edit, note):
        if self.fail_edit:
            raise ReviewError("not verbatim")
        self.edits.append((item.uid, edit))
        return "req_hnew"


def scripted(answers: list[str]):
    queue = list(answers)

    def ask(question: str, default: str | None) -> str:
        answer = queue.pop(0)
        return default or "" if answer == "<default>" else answer

    return ask


def quiet() -> Console:
    return Console(file=io.StringIO(), width=100)


def test_accept_reject_skip_quit() -> None:
    backend = RecordingBackend()
    items = [item("r1"), item("r2"), item("r3"), item("r4")]
    summary = run_review(items, backend, scripted(["a", "r", "too vague", "s", "q"]), quiet())
    assert backend.decisions == [("r1", "accepted", None), ("r2", "rejected", "too vague")]
    assert (summary.accepted, summary.rejected, summary.skipped) == (1, 1, 1)


def test_edit_keeps_defaults_and_reprompts_invalid_choices() -> None:
    backend = RecordingBackend()
    answers = [
        "e",
        "y",
        "The provider shall maintain it.",
        "nobody",
        "provider",
        "may",
        "<default>",
    ]
    answers += [""]  # note
    summary = run_review([item("r1")], backend, scripted(answers), quiet())
    ((uid, edit),) = backend.edits
    assert uid == "r1" and summary.edited == 1
    assert edit.actor == "provider" and edit.modality == "may" and edit.actor_explicit
    assert edit.source_quote == "shall be established"


def test_backend_error_leaves_item_proposed_and_continues() -> None:
    backend = RecordingBackend(fail_edit=True)
    answers = ["e", "n", "<default>", "<default>", "<default>", "<default>", "", "a"]
    summary = run_review([item("r1"), item("r2")], backend, scripted(answers), quiet())
    assert summary.errors == ["r1: not verbatim"]
    assert backend.decisions == [("r2", "accepted", None)]


def test_render_highlights_quote_or_flags_missing_quote() -> None:
    console = Console(file=io.StringIO(), width=100)
    console.print(render_item(item("r1", quote="not in text"), 1, 1))
    assert "quote not found" in console.file.getvalue()


def test_reviewer_name_comes_from_option_first() -> None:
    assert default_reviewer("Jane Reviewer") == "Jane Reviewer"


def test_missing_reviewer_name_is_an_error(monkeypatch) -> None:
    import subprocess

    def no_git(*args, **kwargs):
        raise OSError("git not installed")

    monkeypatch.setattr(subprocess, "run", no_git)
    with pytest.raises(ReviewError):
        default_reviewer(None)
