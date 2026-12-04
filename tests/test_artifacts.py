import json
from datetime import date
from pathlib import Path

import pytest

from compliance_graph.analysis.gaps import EvidenceRef, classify
from compliance_graph.parsing.model import sha256_text
from compliance_graph.product.artifacts import ArtifactError, load_registry
from compliance_graph.product.documents import ProductDocument, ProductSection


def _doc(version: str, texts: list[str], valid_to: date | None = None) -> ProductDocument:
    return ProductDocument(
        id=f"D-1@{version}",
        product="P",
        doc_key="D-1",
        title="Data",
        doc_type="data_governance",
        version=version,
        valid_from=date(2026, 1, 1),
        valid_to=valid_to,
        source_path="x.md",
        sha256="0" * 64,
        sections=[
            ProductSection(
                id=f"D-1@{version}#{i}",
                label=f"D-1 v{version} §{i}",
                number=str(i),
                heading="h",
                text=t,
                text_sha256=sha256_text(t),
            )
            for i, t in enumerate(texts, start=1)
        ],
    )


DOCS = [
    _doc("1.0", ["24 encounters are available.", "Old text."], valid_to=date(2026, 6, 1)),
    _doc("1.1", ["24 encounters are available.", "New text."]),
]


def _registry(tmp_path: Path, **changes) -> Path:
    data = {
        "synthetic": True,
        "product": "P",
        "artifacts": [
            {
                "kind": "dataset",
                "key": "test-set",
                "name": "Test set",
                "version": "1",
                "released": "2026-01-10",
            },
            {
                "kind": "dataset",
                "key": "test-set",
                "version": "2",
                "released": "2026-07-01",
                "supersedes": "1",
                "change_note": "36 encounters",
            },
            {
                "kind": "model",
                "key": "m",
                "version": "1.0",
                "released": "2026-01-10",
                "evaluated_on": ["dataset:test-set@1"],
            },
        ],
        "described_by": [{"artifact": "dataset:test-set@1", "sections": ["D-1@1.1#1"]}],
    }
    data.update(changes)
    path = tmp_path / "artifacts.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_registry_resolves_versions_and_carries_descriptions_to_identical_text(tmp_path) -> None:
    arts = {a.ref: a for a in load_registry(_registry(tmp_path), DOCS)}
    old, new = arts["dataset:test-set@1"], arts["dataset:test-set@2"]
    assert old.valid_to == date(2026, 7, 1) and new.valid_to is None
    assert new.supersedes == "dataset:test-set@1" and new.name == "Test set"  # name inherited
    assert old.id == "P/dataset:test-set@1"
    # §1 has the same text in v1.0 and v1.1, so both describe the dataset; §2 differs.
    assert set(old.described_by) == {"D-1@1.1#1", "D-1@1.0#1"}
    assert arts["model:m@1.0"].evaluated_on == ["dataset:test-set@1"]


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        (
            {"described_by": [{"artifact": "dataset:test-set@1", "sections": ["D-1@9#1"]}]},
            "unknown section",
        ),
        (
            {"described_by": [{"artifact": "model:nope@1", "sections": ["D-1@1.1#1"]}]},
            "unknown artifact",
        ),
        (
            {
                "artifacts": [
                    {
                        "kind": "model",
                        "key": "m",
                        "version": "2",
                        "released": "2026-01-01",
                        "supersedes": "1",
                    }
                ]
            },
            "unknown version",
        ),
        (
            {
                "artifacts": [
                    {"kind": "model", "key": "m", "version": "1", "released": "2026-05-01"},
                    {
                        "kind": "model",
                        "key": "m",
                        "version": "2",
                        "released": "2026-04-01",
                        "supersedes": "1",
                    },
                ]
            },
            "released on or after",
        ),
        (
            {
                "artifacts": [
                    {
                        "kind": "model",
                        "key": "m",
                        "version": "1",
                        "released": "2026-01-01",
                        "evaluated_on": ["model:m@1"],
                    }
                ]
            },
            "not a registered dataset",
        ),
        ({"synthetic": False}, "real product"),
        ({"product": "Other"}, "no documents"),
        (
            {
                "artifacts": [
                    {"kind": "weights", "key": "m", "version": "1", "released": "2026-01-01"}
                ]
            },
            "kind",
        ),
    ],
)
def test_registry_errors_fail_loudly(tmp_path, changes, message) -> None:
    if "artifacts" in changes and "described_by" not in changes:
        changes = {**changes, "described_by": []}
    with pytest.raises(ArtifactError, match=message):
        load_registry(_registry(tmp_path, **changes), DOCS)


def test_real_registry_only_where_allowed(tmp_path) -> None:
    path = _registry(tmp_path, synthetic=False)
    assert load_registry(path, DOCS, allow_real=True)


def _ev(strength: str, current: bool = True, stale: list[str] | None = None) -> EvidenceRef:
    return EvidenceRef(
        section="D-1@1.1#1",
        label="D-1 v1.1 §1",
        heading="h",
        strength=strength,
        quote=None,
        rationale=None,
        status="proposed",
        current=current,
        superseded_by=None,
        stale=stale or [],
    )


def test_evidence_about_a_replaced_version_is_outdated() -> None:
    stale = ["dataset test-set v1 (superseded 2026-07-01 by v2)"]
    assert classify(True, [_ev("full", stale=stale)]) == "outdated"
    assert classify(True, [_ev("full", stale=stale), _ev("partial")]) == "partial"
    assert classify(True, [_ev("full", stale=stale), _ev("full")]) == "covered"
    assert classify(True, [_ev("full")]) == "covered"
