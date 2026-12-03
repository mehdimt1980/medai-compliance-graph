from datetime import date
from pathlib import Path

import pytest

from compliance_graph.analysis.gaps import EvidenceRef, RequirementStatus
from compliance_graph.ui import views


def _status(uid: str, status: str, cid: str, evidence: list[EvidenceRef] | None = None):
    return RequirementStatus(
        uid=uid,
        regulation="AI Act",
        unit_path="Art. 9(2)",
        quoted_path=f"Art. {cid}",
        canonical_id=cid,
        statement="The provider shall do X.",
        source_quote="do X",
        actor="provider",
        modality="shall",
        review_status="proposed",
        judged=True,
        applicable=True,
        evidence=evidence or [],
        status=status,  # type: ignore[arg-type]
    )


def _ev(section: str, current: bool, status: str = "proposed") -> EvidenceRef:
    return EvidenceRef(
        section=section,
        label=section,
        heading="h",
        strength="full",
        quote=None,
        rationale=None,
        status=status,
        current=current,
        superseded_by=None if current else "D v1.1",
    )


def test_status_rows_put_the_worst_first_and_split_evidence_by_version() -> None:
    statuses = [
        _status("r1", "covered", "art_9.par_1", [_ev("D@1.1#1", True)]),
        _status("r2", "gap", "art_9.par_2"),
        _status(
            "r3", "outdated", "art_9.par_3", [_ev("D@1.0#2", False), _ev("X", True, "rejected")]
        ),
    ]
    rows = views.status_rows(statuses, {"r2": {"law then": "same"}})
    assert [r["id"] for r in rows] == ["r2", "r3", "r1"]
    assert rows[0]["law then"] == "same"
    assert (
        rows[1]["evidence (current)"] == ""
        and rows[1]["evidence (superseded or stale)"] == "D@1.0#2"
    )
    assert rows[2]["evidence (current)"] == "D@1.1#1 (full)"
    counts = views.status_counts(statuses)
    assert list(counts)[:4] == ["gap", "outdated", "partial", "covered"]
    assert counts["gap"] == counts["outdated"] == counts["covered"] == 1 and counts["partial"] == 0


def _neighbourhood(**changes):
    n = {
        "text_version": "02024R1689-20260727",
        "version_kind": "consolidated",
        "regulation": "AI Act",
        "provision": "Art. 9(2)(c)",
        "statement": 'The provider shall "evaluate" risks \\ data',
        "actor": "provider",
        "modality": "shall",
        "review_status": "proposed",
        "evidence": [
            {
                "id": "D@1.0#6",
                "label": "D v1.0 §6",
                "heading": "Post-market",
                "strength": "full",
                "status": "proposed",
                "current": False,
                "copied": False,
                "contradicts": [{"id": "U@1.0#1", "label": "U v1.0 §1"}],
            },
            {
                "id": "D@0.9#6",
                "label": "D v0.9 §6",
                "heading": "Post-market",
                "strength": "full",
                "status": "proposed",
                "current": False,
                "copied": True,
                "contradicts": [],
            },
        ],
        "overlaps": [{"provision": "MDR Annex I §3(e)", "statement": "s", "relation": "related"}],
    }
    n.update(changes)
    return n


def test_neighbourhood_dot_escapes_labels_and_shows_the_neighbourhood() -> None:
    dot = views.neighbourhood_dot(_neighbourhood())
    assert dot.startswith("digraph G {") and dot.endswith("}")
    assert '\\"evaluate\\"' in dot and "\\\\ data" in dot  # quotes and backslashes escaped
    assert "D v1.0 §6" in dot and "(superseded)" in dot and "dashed" in dot
    assert "D v0.9" not in dot  # a carried-over copy on a superseded section is left out
    assert "CONTRADICTS" in dot and "OVERLAPS_WITH" in dot
    empty = views.neighbourhood_dot(_neighbourhood(evidence=[], overlaps=[]))
    assert "no evidence linked" in empty


def test_highlight_only_marks_verbatim_quotes() -> None:
    assert views.highlight("a b c", "b") == "a **b** c"
    assert views.highlight("a b c", "x") == "a b c"
    assert views.highlight("a b c", None) == "a b c"


def test_overview_page_renders_with_the_disclaimer(monkeypatch) -> None:
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    from compliance_graph.analysis import asof
    from compliance_graph.graph import db
    from compliance_graph.ui import data

    empty = asof.AsOfAnswer(
        day=date(2026, 12, 3), versions=[], applicability=None, documents=[], requirements=[]
    )
    monkeypatch.setattr(db, "make_driver", lambda settings=None: object())
    monkeypatch.setattr(data, "graph_counts", lambda d, database: {"Provisions": 1649})
    monkeypatch.setattr(data, "review_counts", lambda d, database: {"x": 1})
    monkeypatch.setattr(data, "regulation_versions", lambda d, database: [])
    monkeypatch.setattr(data, "artifacts", lambda d, database: [])
    monkeypatch.setattr(
        data,
        "assessments",
        lambda d, database: [
            {
                "id": "ASM-DA-001",
                "product": "Doku-Assistent",
                "question": "q?",
                "assumptions": ["A1"],
                "conclusion": "c",
            }
        ],
    )
    monkeypatch.setattr(asof, "answer_as_of", lambda *args, **kwargs: empty)

    app = Path(__file__).resolve().parents[1] / "src" / "compliance_graph" / "ui" / "app.py"
    at = AppTest.from_file(str(app), default_timeout=30).run()
    assert not at.exception
    assert any("not legal or regulatory advice" in i.value.lower() for i in at.info)
    assert at.metric[0].value == "1,649"
