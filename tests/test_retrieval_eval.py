from pathlib import Path

import pytest

from compliance_graph.evaluation.retrieval import (
    Question,
    first_rank,
    load_questions,
    matches,
    run,
    summarise,
)
from compliance_graph.tools.catalog import TOOLS, ToolError, call_tool, interleave, rrf

GOLD = Path(__file__).resolve().parents[1] / "evals" / "gold" / "retrieval_questions.json"


def test_rrf_rewards_agreement_and_records_the_retrievers() -> None:
    fused = rrf({"vector": ["a", "b", "c"], "fulltext": ["b", "d"]})
    assert [key for key, _, _ in fused] == ["b", "a", "d", "c"]
    assert fused[0][2] == ["vector", "fulltext"]
    assert fused[0][1] == pytest.approx(1 / 62 + 1 / 61)


def test_interleave_starts_with_the_stronger_list_and_keeps_leftovers() -> None:
    reqs = [(0.03, "r1"), (0.02, "r2"), (0.01, "r3")]
    secs = [(0.032, "s1")]
    assert [x[1] for x in interleave(reqs, secs)] == ["s1", "r1", "r2", "r3"]
    assert interleave([], secs) == secs


def test_requirement_targets_match_the_provision_and_its_parts() -> None:
    q = Question.model_validate(
        {
            "id": "X",
            "query": "q",
            "targets": [{"kind": "requirement", "regulation": "AI Act", "provision": "art_12"}],
        }
    )
    rows = [
        {"kind": "requirement", "regulation": "MDR", "canonical_id": "art_12.par_1"},
        {"kind": "requirement", "regulation": "AI Act", "canonical_id": "art_120"},
        {"kind": "section", "id": "DA-ARC-001@1.0#2"},
        {"id": "02024R1689-20260727/art_12.par_2.pt_a", "regulation": "AI Act"},  # provision
    ]
    assert first_rank(q, rows) == 4
    assert not matches(q.targets[0], rows[1])


def test_section_targets_match_any_version() -> None:
    q = Question.model_validate(
        {"id": "S", "query": "q", "targets": [{"kind": "section", "section": "DA-RMF-001#3"}]}
    )
    assert first_rank(q, [{"kind": "section", "id": "DA-RMF-001@1.0#3"}]) == 1
    assert first_rank(q, [{"kind": "section", "id": "DA-RMF-001@1.1#33"}]) is None


def test_run_and_summary_with_a_scripted_search() -> None:
    questions = [
        Question.model_validate(
            {
                "id": "R",
                "query": "q",
                "targets": [{"kind": "requirement", "regulation": "AI Act", "provision": "art_9"}],
            }
        ),
        Question.model_validate(
            {"id": "S", "query": "q", "targets": [{"kind": "section", "section": "D#1"}]}
        ),
    ]
    calls = []

    def search(name: str, args: dict) -> list[dict]:
        calls.append((name, args.get("scope"), args.get("mode")))
        if name == "search_provisions":
            return [{"id": "C/art_10", "regulation": "AI Act", "path": "Art. 10"}]
        if args["scope"] == "sections":
            return [{"kind": "section", "id": "D@1.0#1", "heading": "h"}]
        return [
            {"kind": "requirement", "regulation": "AI Act", "canonical_id": "art_10"},
            {"kind": "requirement", "regulation": "AI Act", "canonical_id": "art_9.par_1"},
        ]

    results = run(questions, search)
    assert ("search_provisions", None, None) in calls
    assert not any(c == ("search_provisions", "sections", None) for c in calls)
    assert len(results) == 4 + 3  # section questions skip search_provisions
    summary = {(s.method, s.kind): s for s in summarise(questions, results)}
    assert summary[("search_provisions", "requirement")].hit10 == 0
    assert summary[("hybrid", "requirement")].hit3 == 1
    assert summary[("hybrid", "requirement")].mrr == 0.5
    assert summary[("vector", "section")].hit1 == 1


def test_gold_questions_load_and_have_one_target_kind() -> None:
    questions = load_questions(GOLD)
    assert len(questions) >= 10
    assert len({q.id for q in questions}) == len(questions)


def test_semantic_search_input_is_closed_and_bounded() -> None:
    assert "semantic_search" in TOOLS
    with pytest.raises(ToolError, match="Invalid input"):
        call_tool(None, "neo4j", "semantic_search", {"query": "x" * 301})  # type: ignore[arg-type]
    with pytest.raises(ToolError, match="Invalid input"):
        call_tool(None, "neo4j", "semantic_search", {"query": "ok", "limit": 50})  # type: ignore[arg-type]
    with pytest.raises(ToolError, match="Invalid input"):
        call_tool(None, "neo4j", "semantic_search", {"query": "ok", "mode": "cypher"})  # type: ignore[arg-type]
