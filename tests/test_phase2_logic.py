import json

import pytest

from compliance_graph.analysis.gaps import EvidenceRef, RequirementStatus, classify
from compliance_graph.evaluation.planted import (
    AnswerKey,
    ContradictionEntry,
    KeyEntry,
    evaluate,
    matches,
)
from compliance_graph.evidence.candidates import (
    CandidateSection,
    RequirementCandidates,
    SectionPair,
)
from compliance_graph.evidence.judging import (
    contradiction_problems,
    contradiction_task,
    evidence_links,
    evidence_problems,
    evidence_task,
)
from compliance_graph.evidence.schema import ContradictionAnswer, EvidenceAnswer
from compliance_graph.providers.fake_provider import FakeProvider
from compliance_graph.tasks import check_answers, run_tasks

S1 = CandidateSection("D-1@1.0#1", "D-1 v1.0 §1", "Logging", "The system records all events.", 0.9)
S2 = CandidateSection("D-2@1.0#3", "D-2 v1.0 §3", "Hosting", "Hardware is chosen locally.", 0.8)


def candidate() -> RequirementCandidates:
    return RequirementCandidates(
        uid="req_1",
        regulation="AI Act",
        quoted_path="Art. 12(1)",
        statement="The provider shall ensure automatic logging.",
        actor="provider",
        modality="shall",
        source_quote="shall technically allow for the automatic recording of events",
        sections=[S1, S2],
    )


def judgement(section: str, verdict: str, quote: str | None) -> dict:
    return {
        "section": section,
        "verdict": verdict,
        "quote": quote,
        "rationale": "Because the text says so.",
        "confidence": 0.8,
    }


def evidence(*judgements: dict) -> EvidenceAnswer:
    return EvidenceAnswer.model_validate({"judgements": list(judgements)})


def test_evidence_answer_must_judge_every_candidate_once() -> None:
    problems = evidence_problems(
        evidence(judgement("S1", "none", None), judgement("S1", "none", None)), candidate()
    )
    assert any("missing for S2" in p for p in problems)
    assert any("more than one judgement for S1" in p for p in problems)
    assert evidence_problems(
        evidence(judgement("S1", "none", None), judgement("S9", "none", None)), candidate()
    )


def test_evidence_quotes_must_be_verbatim_from_their_section() -> None:
    good = evidence(judgement("S1", "full", "records all events"), judgement("S2", "none", None))
    assert evidence_problems(good, candidate()) == []
    wrong_section = evidence(
        judgement("S1", "none", None), judgement("S2", "partial", "records all events")
    )
    assert any(
        "not a verbatim substring of S2" in p for p in evidence_problems(wrong_section, candidate())
    )
    none_with_quote = evidence(judgement("S1", "none", "records"), judgement("S2", "none", None))
    assert any("set quote to null" in p for p in evidence_problems(none_with_quote, candidate()))


def test_prompt_carries_item_key_and_candidates() -> None:
    task = evidence_task(candidate(), "Doku-Assistent")
    assert "Item: req_1" in task.user
    assert "[S1] D-1 v1.0 §1 — Logging" in task.user and "[S2]" in task.user


def test_runner_retries_caches_and_maps_links(tmp_path) -> None:
    task = evidence_task(candidate(), "P")
    bad = json.dumps({"judgements": [judgement("S1", "full", "invented")]})
    good = json.dumps(
        {
            "judgements": [
                judgement("S1", "full", "records all events"),
                judgement("S2", "none", None),
            ]
        }
    )
    provider = FakeProvider(responses=[bad, good])
    (outcome,) = run_tasks([task], provider, tmp_path, "evidence")
    assert outcome.attempts == 2 and not outcome.first_attempt_valid and outcome.error is None
    links = evidence_links([candidate()], [outcome])
    assert [(link["section"], link["strength"]) for link in links] == [("D-1@1.0#1", "full")]

    (again,) = run_tasks([task], FakeProvider(responses=[]), tmp_path, "evidence")
    assert again.cached and again.value == outcome.value


def test_runner_fails_loudly_after_retry(tmp_path) -> None:
    bad = json.dumps({"judgements": [judgement("S1", "full", "invented")]})
    (outcome,) = run_tasks(
        [evidence_task(candidate(), "P")], FakeProvider(responses=[bad, bad]), tmp_path, "e"
    )
    assert outcome.value is None and "verbatim" in outcome.error


def test_check_answers_reports_missing_and_failing() -> None:
    task = evidence_task(candidate(), "P")
    assert check_answers([task], {})["req_1"] == "missing"
    bad = {"judgements": [judgement("S1", "none", None)]}
    assert "missing for S2" in check_answers([task], {"req_1": bad})["req_1"]
    good = {"judgements": [judgement("S1", "none", None), judgement("S2", "none", None)]}
    assert check_answers([task], {"req_1": [bad, good]})["req_1"] is None


def test_contradiction_quotes_must_come_from_the_right_section() -> None:
    pair = SectionPair(S1, S2, 0.8)
    answer = ContradictionAnswer(
        contradicts=True,
        quote_a="records all events",
        quote_b="Hardware is chosen locally",
        rationale="Both cannot hold.",
        confidence=0.7,
    )
    assert contradiction_problems(answer, pair) == []
    swapped = answer.model_copy(update={"quote_a": "Hardware", "quote_b": "records"})
    assert len(contradiction_problems(swapped, pair)) == 2
    no = ContradictionAnswer(
        contradicts=False, quote_a=None, quote_b=None, rationale="Different topics", confidence=0.9
    )
    assert contradiction_problems(no, pair) == []
    assert "Item: D-1@1.0#1|D-2@1.0#3" in contradiction_task(pair, "P").user


def ref(current: bool, strength: str = "full", status: str = "proposed") -> EvidenceRef:
    return EvidenceRef(
        section="s",
        label="l",
        heading="h",
        strength=strength,
        quote="q",
        rationale="r",
        status=status,
        current=current,
        superseded_by=None if current else "D@2",
    )


@pytest.mark.parametrize(
    ("judged", "evidence_refs", "expected"),
    [
        (False, [], "not_assessed"),
        (True, [], "gap"),
        (True, [ref(True)], "covered"),
        (True, [ref(True, "partial")], "partial"),
        (True, [ref(False)], "outdated"),
        (True, [ref(False), ref(True, "partial")], "partial"),
        (True, [ref(True, status="rejected")], "gap"),
    ],
)
def test_classify(judged, evidence_refs, expected) -> None:
    assert classify(judged, evidence_refs) == expected


def test_requirements_outside_the_assessments_applicability_are_not_gaps() -> None:
    assert classify(True, [], applicable=False) == "not_applicable"


def status(uid: str, cid: str, quote: str, value: str, regulation: str = "AI Act"):
    return RequirementStatus(
        uid=uid,
        regulation=regulation,
        unit_path="u",
        quoted_path="q",
        canonical_id=cid,
        statement="s",
        source_quote=quote,
        actor="provider",
        modality="shall",
        review_status="proposed",
        judged=True,
        applicable=True,
        evidence=[],
        status=value,
    )


def test_answer_key_matching_uses_provision_prefix_and_quote() -> None:
    entry = KeyEntry(id="G", regulation="ai_act", provision="art_12.par_1")
    assert matches(entry, status("a", "art_12.par_1", "x", "gap"))
    assert matches(entry, status("a", "art_12.par_1.pt_a", "x", "gap"))
    assert not matches(entry, status("a", "art_12.par_10", "x", "gap"))
    assert not matches(entry, status("a", "art_12.par_1", "x", "gap", regulation="MDR"))
    quoted = KeyEntry(id="Q", regulation="ai_act", provision="art_10", quote_contains="Biases")
    assert matches(quoted, status("a", "art_10.par_2.pt_f", "possible biases", "gap"))
    assert not matches(quoted, status("a", "art_10.par_2.pt_b", "data collection", "gap"))


def test_evaluate_counts_detections_false_gaps_and_unplanted_findings() -> None:
    key = AnswerKey(
        description="d",
        synthetic=True,
        product="P",
        gaps=[KeyEntry(id="G1", regulation="ai_act", provision="art_12.par_1")],
        outdated=[KeyEntry(id="O1", regulation="ai_act", provision="art_9.par_2.pt_c")],
        covered=[
            KeyEntry(id="C1", regulation="ai_act", provision="art_9.par_1"),
            KeyEntry(id="C2", regulation="ai_act", provision="art_99"),
        ],
        contradictions=[ContradictionEntry(id="X1", a="D-1 §1", b="D-2 §3", why="w")],
    )
    statuses = [
        status("g", "art_12.par_1", "q", "partial"),
        status("o", "art_9.par_2.pt_c", "q", "outdated"),
        status("c", "art_9.par_1", "q", "gap"),
        status("u", "art_15.par_1", "q", "gap"),
    ]
    from compliance_graph.analysis.gaps import Contradiction

    found = [
        Contradiction(
            a="x",
            a_label="D-2 v1.0 §3",
            b="y",
            b_label="D-1 v1.0 §1",
            quote_a=None,
            quote_b=None,
            rationale="r",
            status="proposed",
            model="m",
        )
    ]
    result = evaluate(key, statuses, found)
    by_id = {r.entry.id: r for r in result.entries}
    assert by_id["G1"].correct and not by_id["G1"].strict
    assert by_id["O1"].correct and by_id["O1"].strict
    assert not by_id["C1"].correct  # a false gap
    assert result.unmatched_entries == ["C2"]
    assert result.contradictions[0].found
    assert [s.uid for s in result.unplanted_gaps] == ["u"]


def test_fulltext_query_keeps_only_plain_words() -> None:
    from compliance_graph.evidence.candidates import fulltext_query

    query = fulltext_query('The provider shall: "log" events (AND) OR* name~2 title:x', "events")
    assert query == "events name title"  # "name~2" splits into "name" and "2" (dropped)
    assert all(ch.isalnum() or ch == " " for ch in query)


def test_fusion_ranks_by_both_lists_and_prefers_current_duplicates() -> None:
    from compliance_graph.evidence.candidates import _fuse

    old = {"id": "R@1.0#1", "sha": "same", "current": False}
    new = {"id": "R@1.1#1", "sha": "same", "current": True}
    other = {"id": "X@1.0#1", "sha": "x", "current": True}
    # "same" is ranked first in both lists (and found twice), "x" only second in one.
    fused = _fuse([[old, other], [new]], k=5)
    assert [row["id"] for row, _ in fused] == ["R@1.1#1", "X@1.0#1"]
    assert _fuse([[old, other], [new]], k=1)[0][0]["id"] == "R@1.1#1"


def test_statuses_from_judgements_maps_labels_and_carries_identical_text() -> None:
    from compliance_graph.evaluation.planted import SectionInfo, statuses_from_judgements

    sections = {
        "R@1.1#1": SectionInfo(
            id="R@1.1#1",
            label="R v1.1 §1",
            heading="h",
            doc_key="R",
            text_sha256="same",
            current=True,
            superseded_by=None,
        ),
        "R@1.0#1": SectionInfo(
            id="R@1.0#1",
            label="R v1.0 §1",
            heading="h",
            doc_key="R",
            text_sha256="same",
            current=False,
            superseded_by="R@1.1",
        ),
        "R@1.0#6": SectionInfo(
            id="R@1.0#6",
            label="R v1.0 §6",
            heading="h",
            doc_key="R",
            text_sha256="old",
            current=False,
            superseded_by="R@1.1",
        ),
    }
    base = [
        status("a", "art_9.par_1", "q", "gap"),
        status("b", "art_9.par_2.pt_c", "q", "gap"),
        status("c", "art_12.par_1", "q", "gap"),
    ]
    outcomes = {
        "a": {"judgements": [{"section": "S2", "verdict": "full", "quote": "x"}]},
        "b": {"judgements": [{"section": "S1", "verdict": "full", "quote": "y"}]},
        "c": None,  # the judge failed on this one
    }
    candidates = {"a": ["R@1.0#6", "R@1.1#1"], "b": ["R@1.0#6"], "c": []}
    result = {s.uid: s for s in statuses_from_judgements(base, outcomes, candidates, sections)}
    assert result["a"].status == "covered"
    assert {e.section for e in result["a"].evidence} == {"R@1.1#1", "R@1.0#1"}  # carried over
    assert result["b"].status == "outdated"
    assert result["c"].status == "not_assessed"
