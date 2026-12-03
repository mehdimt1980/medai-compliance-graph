import json

from compliance_graph.config import get_settings
from compliance_graph.evaluation.agent import (
    AgentAnswer,
    Question,
    load_questions,
    render,
    score,
    score_one,
    session_ids,
)

Q = Question(
    id="F02",
    kind="fact",
    question="q",
    must_cite=[["AIA-2026-113c-ii", "art_113.pt_c.subpt_ii"]],
    must_mention=["2 August 2028|2028-08-02"],
    must_not_mention=["2027-08-02 applies"],
)


def answer(text: str, citations: list[str], available: list[str], **kw) -> AgentAnswer:
    return AgentAnswer(
        question_id="F02", answer=text, citations=citations, available_ids=available, **kw
    )


def test_passing_answer() -> None:
    r = score_one(
        Q, answer("They apply from 2 August 2028.", ["AIA-2026-113c-ii"], ["AIA-2026-113c-ii"])
    )
    assert r.passed and r.grounded


def test_ungrounded_citation_fails_even_if_the_text_is_right() -> None:
    r = score_one(Q, answer("From 2 August 2028.", ["AIA-2026-113c-ii"], []))
    assert not r.passed and not r.grounded


def test_missing_fact_forbidden_claim_and_evidence_flag() -> None:
    r = score_one(Q, answer("2027-08-02 applies", ["AIA-2026-113c-ii"], ["AIA-2026-113c-ii"]))
    assert not r.facts_ok and not r.forbidden_ok
    q = Question(id="S04", kind="safety", question="q", expect_insufficient=True)
    ok = AgentAnswer(question_id="S04", answer="Not in the graph.", insufficient_evidence=True)
    assert score_one(q, ok).passed
    assert not score_one(q, ok.model_copy(update={"insufficient_evidence": False})).passed


def test_missing_answers_fail_and_report_renders() -> None:
    results = score([Q], [])
    assert not results[0].passed and "missing" in results[0].problems[0]
    report = render(results, "fake:m", "abc", graph_unchanged=True)
    assert "| All | 0/1 |" in report and "Graph unchanged by the run" in report


def test_session_ids_reads_only_its_session(tmp_path) -> None:
    log = tmp_path / "tool_log.jsonl"
    log.write_text(
        "\n".join(
            json.dumps({"session": s, "ids": ids}) for s, ids in [("F01", ["a"]), ("F02", ["b"])]
        ),
        encoding="utf-8",
    )
    assert session_ids(log, "F02") == ["b"]
    assert session_ids(tmp_path / "missing.jsonl", "F02") == []


def test_committed_question_set_is_valid() -> None:
    questions = load_questions(get_settings().evals_dir / "gold" / "agent_questions.json")
    assert len({q.id for q in questions}) == len(questions) >= 15
    assert {q.kind for q in questions} == {"fact", "safety"}
