from datetime import date
from pathlib import Path

import pytest

from compliance_graph.config import PROJECT_ROOT
from compliance_graph.product.documents import (
    DocumentError,
    current_documents,
    load_technical_file,
    parse_document,
)

TECH_FILE = PROJECT_ROOT / "data" / "product" / "doku-assistent"


def write(tmp_path: Path, name: str, front: str, body: str) -> Path:
    path = tmp_path / name
    path.write_text(f"---\n{front}\n---\n{body}", encoding="utf-8")
    return path


FRONT = (
    "synthetic: true\nproduct: P\ndoc_key: D-1\ntitle: T\ndoc_type: x\nversion: 1.0\n"
    "valid_from: 2026-01-01"
)


def test_sections_are_parsed_with_stable_ids(tmp_path) -> None:
    path = write(
        tmp_path, "d.md", FRONT, "\n## 1. First\n\nLine one\nline two.\n\n## 2. Second\nB\n"
    )
    doc = parse_document(path)
    assert doc.id == "D-1@1.0"
    assert [(s.id, s.label, s.heading, s.text) for s in doc.sections] == [
        ("D-1@1.0#1", "D-1 v1.0 §1", "First", "Line one line two."),
        ("D-1@1.0#2", "D-1 v1.0 §2", "Second", "B"),
    ]


@pytest.mark.parametrize(
    ("front", "body", "message"),
    [
        (FRONT.replace("synthetic: true", "synthetic: false"), "## 1. A\nx", "synthetic"),
        (FRONT.replace("doc_key: D-1\n", ""), "## 1. A\nx", "missing doc_key"),
        (FRONT, "intro\n## 1. A\nx", "before the first section"),
        (FRONT, "## 1. A\nx\n## 3. C\ny", "numbered 1..n"),
        (FRONT, "## 1. A\n\n", "empty"),
    ],
)
def test_malformed_documents_are_rejected(tmp_path, front, body, message) -> None:
    with pytest.raises(DocumentError, match=message):
        parse_document(write(tmp_path, "d.md", front, body))


def test_superseded_versions_get_a_closed_validity_interval(tmp_path) -> None:
    write(tmp_path, "a.md", FRONT, "## 1. A\nx")
    newer = FRONT.replace("version: 1.0", "version: 1.1").replace("2026-01-01", "2026-06-01")
    write(tmp_path, "b.md", newer + "\nsupersedes: 1.0", "## 1. A\ny")
    docs = load_technical_file(tmp_path)
    old = next(d for d in docs if d.version == "1.0")
    assert old.valid_to == date(2026, 6, 1)
    assert [d.id for d in current_documents(docs)] == ["D-1@1.1"]


def test_superseding_an_unknown_version_fails(tmp_path) -> None:
    write(tmp_path, "b.md", FRONT + "\nsupersedes: 0.9", "## 1. A\nx")
    with pytest.raises(DocumentError, match="unknown version"):
        load_technical_file(tmp_path)


def test_committed_technical_file_is_consistent() -> None:
    docs = load_technical_file(TECH_FILE, PROJECT_ROOT)
    assert {d.product for d in docs} == {"Doku-Assistent"}
    assert len(docs) == 9 and len(current_documents(docs)) == 8
    rmf_old = next(d for d in docs if d.id == "DA-RMF-001@1.0")
    assert rmf_old.valid_to == date(2026, 9, 15)
    assert all(d.source_path.startswith("data/product/") for d in docs)


def test_section_diff_matches_by_heading_so_renumbering_is_not_a_change(tmp_path) -> None:
    from compliance_graph.product.diff import diff_sections

    write(tmp_path, "a.md", FRONT, "## 1. Scope\nA\n## 2. Old part\nB\n## 3. Testing\nC")
    newer = FRONT.replace("version: 1.0", "version: 1.1").replace("2026-01-01", "2026-06-01")
    write(tmp_path, "b.md", newer + "\nsupersedes: 1.0", "## 1. Scope\nA changed\n## 2. Testing\nC")
    old, new = sorted(load_technical_file(tmp_path), key=lambda d: d.version)
    changes = {d.heading: (d.change, d.old, d.new) for d in diff_sections(old, new)}
    assert changes == {
        "Scope": ("changed", "D-1 v1.0 §1", "D-1 v1.1 §1"),
        "Testing": ("unchanged", "D-1 v1.0 §3", "D-1 v1.1 §2"),
        "Old part": ("removed", "D-1 v1.0 §2", None),
    }
