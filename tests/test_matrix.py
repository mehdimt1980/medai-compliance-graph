import io
from datetime import date

from openpyxl import load_workbook

from compliance_graph.analysis.matrix import (
    DECISIONS,
    DISCLAIMER,
    ContradictionRow,
    EvidenceRow,
    Matrix,
    MatrixRow,
    write_xlsx,
)


def _matrix(statement: str = "The provider shall keep logs.") -> Matrix:
    row = MatrixRow(
        id="req_1",
        regulation="AI Act",
        provision="Art. 12(1)",
        provision_id="02024R1689-20260727/art_12.par_1",
        actor="provider",
        modality="shall",
        statement=statement,
        source_quote="shall technically allow for the automatic recording of events",
        status="outdated",
        evidence_current=[],
        evidence_superseded=["D v1.0 §6 (full): “logs are kept”"],
        overlaps=["MDR Annex I §17.2 (related, req_2)"],
        applies=None,
        law_on_date="same",
        review_status="proposed",
        produced_by="fake:model",
        text_version="02024R1689-20260727",
        source_url="https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:02024R1689-20260727",
    )
    return Matrix(
        assessment_id="ASM-T",
        product="TestProduct",
        question="q?",
        assumptions=["A1", "A2"],
        conclusion="c",
        day=date(2026, 12, 3),
        law_in_force=["AI Act: 02024R1689-20260727 (consolidated)"],
        documents=["D@1.1 Doc (valid from 2026-06-01)"],
        applicability=None,
        generated_at="2026-12-03 12:00 UTC",
        git_rev="abc",
        rows=[row],
        evidence=[
            EvidenceRow(
                requirement_id="req_1",
                provision="AI Act Art. 12(1)",
                section_id="D@1.0#6",
                section="D v1.0 §6 Logs",
                document_version="D v1.0",
                valid_on_date=False,
                strength="full",
                link_status="proposed",
                quote="logs are kept",
                rationale="r",
                proposed_by="fake:model",
                carried_over_from=None,
            )
        ],
        contradictions=[
            ContradictionRow(
                section_a="A §1",
                quote_a="x",
                section_b="B §2",
                quote_b="not x",
                rationale="r",
                status="proposed",
                proposed_by="m",
            )
        ],
    )


def _load(matrix: Matrix):
    buffer = io.BytesIO()
    write_xlsx(matrix, buffer)
    buffer.seek(0)
    return load_workbook(buffer)


def test_workbook_has_the_sheets_disclaimer_and_reviewer_columns() -> None:
    wb = _load(_matrix())
    assert wb.sheetnames == ["Overview", "Traceability matrix", "Evidence links", "Contradictions"]
    assert wb["Overview"]["A3"].value == DISCLAIMER
    ws = wb["Traceability matrix"]
    header = [c.value for c in ws[1]]
    assert header[:3] == ["Requirement ID", "Regulation", "Provision"]
    assert header[-4:] == ["Reviewer decision", "Reviewer comment", "Owner", "Due date"]
    row = {h: ws.cell(row=2, column=i + 1).value for i, h in enumerate(header)}
    assert row["Status"] == "outdated"
    assert row[
        "Evidence lost: superseded document, or stale (describes a replaced model/dataset)"
    ].startswith("D v1.0 §6 (full)")
    assert row["Applies on date (AI Act rule)"] == "–"
    assert row["Reviewer decision"] is None
    assert ws["Q2"].hyperlink.target.startswith("https://eur-lex.europa.eu/")
    (decision, due) = ws.data_validations.dataValidation
    assert decision.formula1 == '"' + ",".join(DECISIONS) + '"'
    assert str(decision.sqref) == "R2" and due.type == "date"
    assert ws.freeze_panes == "C2" and ws.auto_filter.ref == "A1:U2"
    assert wb["Evidence links"]["F2"].value == "no"  # valid_on_date
    assert wb["Contradictions"]["D2"].value == "not x"


def test_text_that_looks_like_a_formula_is_stored_as_text() -> None:
    ws = _load(_matrix(statement='=HYPERLINK("http://evil.example","click")'))[
        "Traceability matrix"
    ]
    cell = ws["F2"]
    assert cell.data_type == "s"
    assert cell.value.startswith("=HYPERLINK")


def test_status_counts_cover_every_status() -> None:
    counts = _matrix().status_counts()
    assert counts["outdated"] == 1 and sum(counts.values()) == 1
    assert list(counts)[:2] == ["gap", "outdated"]
