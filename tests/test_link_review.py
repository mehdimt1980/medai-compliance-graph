import io

from rich.console import Console

from compliance_graph.review.links import LinkItem, render_link, run_link_review


def item(i: str) -> LinkItem:
    return LinkItem(
        id=i,
        kind="evidence",
        source="DA-HO-001 v1.0 §5 — Deciding not to use the output",
        source_text="The clinician can discard the whole draft.",
        target="AI Act Art. 14(4)(d) — The provider shall ...",
        quote="discard the whole draft",
        label="partial",
        rationale="Discarding covers part of the requirement.",
        proposed_by="fake:fake-model",
    )


def test_link_review_records_decisions_and_reprompts() -> None:
    decided = []
    answers = iter(["x", "a", "", "r", "wrong section", "s", "q"])
    summary = run_link_review(
        [item("1"), item("2"), item("3"), item("4")],
        lambda it, decision, note: decided.append((it.id, decision, note)) or 1,
        lambda question, default: next(answers),
        Console(file=io.StringIO()),
    )
    assert decided == [("1", "accepted", None), ("2", "rejected", "wrong section")]
    assert (summary.accepted, summary.rejected, summary.skipped) == (1, 1, 1)


def test_render_highlights_the_quote() -> None:
    console = Console(file=io.StringIO(), width=120)
    console.print(render_link(item("1"), 1, 1))
    out = console.file.getvalue()
    assert "discard the whole draft" in out and "Rationale" in out
