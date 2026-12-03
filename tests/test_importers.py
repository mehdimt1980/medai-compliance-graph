import shutil
from datetime import date
from pathlib import Path

import pytest

from compliance_graph.product.documents import (
    DocumentError,
    parse_document,
    real_documents_allowed,
)
from compliance_graph.product.importers import (
    MAX_SECTION_CHARS,
    DocumentImportError,
    DocumentMeta,
    RawSection,
    read_document,
    tidy,
    to_markdown,
)

META = DocumentMeta(
    product="Acme Monitor",
    doc_key="AM-RMF-001",
    title=None,
    doc_type="risk_management",
    version="2.0",
    valid_from=date(2026, 5, 1),
)
LONG = " ".join(f"Sentence {i} about the residual risk of alarm fatigue." for i in range(120))


def _stress_docx(path: Path) -> Path:
    """Nested headings with an empty parent, a table, a bullet list, a section longer than
    MAX_SECTION_CHARS, and a running header over several pages."""
    import docx

    d = docx.Document()
    d.sections[0].header.paragraphs[0].text = "Acme Monitor · AM-RMF-001 v2.0 · controlled copy"
    d.add_heading("Risk Management File", level=0)
    d.add_heading("1 Scope", level=1)
    d.add_paragraph("This file covers the alarm algorithm of Acme Monitor.")
    d.add_heading("2 Hazard analysis", level=1)
    d.add_heading("2.1 Identified hazards", level=2)
    d.add_paragraph("Hazards were identified in workshops with ICU nurses.")
    table = d.add_table(rows=2, cols=3)
    for row, values in zip(
        table.rows, [("ID", "Hazard", "Severity"), ("H1", "Missed alarm", "S4")], strict=True
    ):
        for cell, value in zip(row.cells, values, strict=True):
            cell.text = value
    d.add_paragraph("Alarm thresholds are reviewed quarterly.", style="List Bullet")
    d.add_heading("2.2 Residual risk", level=2)
    for _ in range(3):
        d.add_paragraph(LONG)
    d.save(str(path))
    return path


def test_docx_import_keeps_text_tables_and_structure(tmp_path) -> None:
    doc = read_document(_stress_docx(tmp_path / "rmf.docx"))
    assert doc.kind == "docx" and doc.title == "Risk Management File"
    headings = [s.heading for s in doc.sections]
    assert headings[0] == "1 Scope"
    assert headings[1] == "2 Hazard analysis › 2.1 Identified hazards"  # empty parent merged
    assert "ID | Hazard | Severity" in doc.sections[1].paragraphs
    assert "H1 | Missed alarm | S4" in doc.sections[1].paragraphs
    assert "Alarm thresholds are reviewed quarterly." in doc.sections[1].paragraphs
    residual = [s for s in doc.sections if s.heading.startswith("2.2 Residual risk")]
    assert residual[0].heading == f"2.2 Residual risk (part 1 of {len(residual)})"
    assert all(len(s.text) <= MAX_SECTION_CHARS for s in residual)
    assert " ".join(s.text for s in residual) == " ".join([LONG] * 3)  # text unchanged
    assert all("controlled copy" not in s.text for s in doc.sections)  # header is not body


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice not installed")
def test_pdf_import_drops_running_headers_and_finds_headings(tmp_path) -> None:
    from compliance_graph.evaluation.import_roundtrip import docx_to_pdf

    pdf = docx_to_pdf(_stress_docx(tmp_path / "rmf.docx"), tmp_path)
    assert pdf is not None
    doc = read_document(pdf)
    assert doc.title == "Risk Management File"
    assert any("controlled copy" in line for line in doc.dropped)
    assert all("controlled copy" not in s.text for s in doc.sections)
    assert doc.sections[0].heading == "1 Scope"
    assert doc.sections[0].locations == ["p. 1"]
    assert any(s.heading.startswith("2.2 Residual risk") for s in doc.sections)
    assert "Missed alarm" in " ".join(s.text for s in doc.sections)


def test_markdown_and_text_readers(tmp_path) -> None:
    md = tmp_path / "ifu.md"
    md.write_text(
        "# Instructions\n\nIntro text.\n\n## 1. Use\nOnly for adults.\n\n"
        "## 2. Limits\nNo children.\n"
    )
    doc = read_document(md)
    assert doc.title == "Instructions"
    assert [s.heading for s in doc.sections] == [
        "Text before the first heading",
        "1. Use",
        "2. Limits",
    ]
    txt = tmp_path / "plan.txt"
    txt.write_text("1 Purpose\nThe plan.\n\n1.1 Scope of use\nWards only.\nNot ICU.\n")
    doc = read_document(txt)
    assert [s.heading for s in doc.sections] == ["1 Purpose", "1.1 Scope of use"]
    assert doc.sections[1].text == "Wards only. Not ICU."


def test_unsupported_and_empty_files_fail_loudly(tmp_path) -> None:
    with pytest.raises(DocumentImportError, match="unsupported"):
        read_document(tmp_path / "x.xlsx")
    empty = tmp_path / "empty.md"
    empty.write_text("\n\n")
    with pytest.raises(DocumentImportError, match="no text"):
        read_document(empty)


def test_tidy_merges_empty_headings_and_splits_long_sections() -> None:
    out = tidy(
        [
            RawSection("3 Risk"),
            RawSection("3.1 Hazards", ["a"], ["p. 1"]),
            RawSection("4 Long", [LONG, LONG], ["p. 2", "p. 3"]),
        ]
    )
    assert out[0].heading == "3 Risk › 3.1 Hazards"
    parts = out[1:]
    assert parts[0].heading == f"4 Long (part 1 of {len(parts)})" and len(parts) > 2
    assert all(len(p.text) <= MAX_SECTION_CHARS for p in parts)
    assert " ".join(p.text for p in parts) == f"{LONG} {LONG}"  # text unchanged


def test_imported_document_loads_with_provenance_only_where_real_documents_are_allowed(
    tmp_path,
) -> None:
    source = _stress_docx(tmp_path / "rmf.docx")
    target = tmp_path / "AM-RMF-001_v2.0.md"
    target.write_text(to_markdown(source, read_document(source), META), encoding="utf-8")

    with pytest.raises(DocumentError, match="real"):
        parse_document(target)
    doc = parse_document(target, allow_real=True)
    assert doc.synthetic is False and doc.title == "Risk Management File"
    assert doc.provenance["source_file"] == "rmf.docx"
    assert len(doc.provenance["source_sha256"]) == 64
    assert doc.provenance["imported_with"].endswith("(docx)")
    assert doc.sections[0].source_location == "¶ 2 – ¶ 3"
    assert doc.sections[1].text.startswith("Hazards were identified")
    assert [s.number for s in doc.sections] == [str(i) for i in range(1, len(doc.sections) + 1)]


def test_paragraphs_that_look_like_structure_are_refused(tmp_path) -> None:
    from compliance_graph.product.importers import ImportedDocument

    source = tmp_path / "x.md"
    source.write_text("x")
    doc = ImportedDocument("T", [RawSection("1 A", ["## 2. Not a heading"], ["line 1"])], "md")
    with pytest.raises(DocumentImportError, match="starts like a section heading"):
        to_markdown(source, doc, META)
    with pytest.raises(DocumentImportError, match="doc_key"):
        to_markdown(source, doc, DocumentMeta(**{**META.__dict__, "doc_key": "../evil"}))


def test_real_documents_only_outside_tracked_folders(tmp_path) -> None:
    root = tmp_path / "repo"
    assert real_documents_allowed(root / "data" / "private" / "acme", root)
    assert real_documents_allowed(tmp_path / "elsewhere", root)
    assert not real_documents_allowed(root / "data" / "product" / "acme", root)
    assert not real_documents_allowed(root, root)
