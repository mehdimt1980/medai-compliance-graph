"""Requirements traceability matrix: requirement → legal source → evidence → status → review.

The deliverable a regulatory-affairs person works in: one row per in-scope requirement, with
the verbatim legal text and its source, the technical-file evidence (current and superseded),
the status on a date, cross-regulation overlaps, and empty columns for the human decision.
``build_matrix`` reads the graph; ``write_xlsx`` turns the result into an Excel workbook.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, BinaryIO

from neo4j import Driver
from pydantic import BaseModel

from compliance_graph.analysis.asof import AsOfAnswer, answer_as_of
from compliance_graph.analysis.gaps import STATUS_ORDER, contradictions
from compliance_graph.legal.applicability import RuleSet

DISCLAIMER = (
    "Research prototype. Not legal or regulatory advice, and not a substitute for a notified "
    "body or a regulatory expert. Requirements and evidence links are machine-proposed unless "
    "their review status says accepted; every entry must be checked by a qualified person."
)

STATUS_MEANING = {
    "gap": "Judged; no evidence in any document version.",
    "outdated": "Evidence exists only in superseded document versions.",
    "partial": "Only partial evidence in current documents.",
    "covered": "A current document section fully evidences the requirement.",
    "not_assessed": "Never judged by an evidence-linking run (no claim either way).",
    "not_applicable": "The assessment assigns it to another party, or it is a permission.",
}

DECISIONS = ["accepted", "rejected", "needs evidence", "not applicable"]


class MatrixRow(BaseModel):
    id: str
    regulation: str
    provision: str
    provision_id: str
    actor: str
    modality: str
    statement: str
    source_quote: str
    status: str
    evidence_current: list[str]
    evidence_superseded: list[str]
    overlaps: list[str]
    applies: bool | None
    law_on_date: str
    review_status: str
    produced_by: str
    text_version: str
    source_url: str


class EvidenceRow(BaseModel):
    requirement_id: str
    provision: str
    section_id: str
    section: str
    document_version: str
    valid_on_date: bool
    strength: str
    link_status: str
    quote: str | None
    rationale: str | None
    proposed_by: str
    carried_over_from: str | None
    stale: list[str] = []  # superseded model/dataset versions the section describes


class ContradictionRow(BaseModel):
    section_a: str
    quote_a: str | None
    section_b: str
    quote_b: str | None
    rationale: str | None
    status: str
    proposed_by: str | None


class Matrix(BaseModel):
    assessment_id: str
    product: str
    question: str
    assumptions: list[str]
    conclusion: str
    day: date
    law_in_force: list[str]
    documents: list[str]
    applicability: str | None
    generated_at: str
    git_rev: str
    rows: list[MatrixRow]
    evidence: list[EvidenceRow]
    contradictions: list[ContradictionRow]

    def status_counts(self) -> dict[str, int]:
        counts = Counter(r.status for r in self.rows)
        return {s: counts.get(s, 0) for s in STATUS_ORDER}


def _details(driver: Driver, db: str, uids: list[str]) -> dict[str, dict[str, Any]]:
    records, _, _ = driver.execute_query(
        """
        UNWIND $uids AS uid
        MATCH (r:Requirement {uid: uid})-[:QUOTES]->(q:Provision)
        MATCH (v:RegulationVersion {celex: q.celex})
        RETURN r.uid AS uid, q.uid AS provision_id, v.celex AS text_version,
               v.source_url AS source_url,
               coalesce([(r)-[:EXTRACTED_IN]->(run:ExtractionRun)
                         | run.provider + ':' + run.model][0], r.extraction_method)
                 AS produced_by,
               [(r)-[o:OVERLAPS_WITH]-(m:Requirement)-[:QUOTES]->(mq:Provision)
                WHERE coalesce(o.status, 'proposed') <> 'rejected'
                | mq.regulation + ' ' + mq.path + ' (' + o.relation + ', ' + m.uid + ')']
                 AS overlaps
        """,
        uids=uids,
        database_=db,
        routing_="r",
    )
    return {r["uid"]: dict(r) for r in records}


def _evidence_rows(driver: Driver, db: str, assessment: str, day: date) -> list[EvidenceRow]:
    records, _, _ = driver.execute_query(
        """
        MATCH (a:Assessment {id: $assessment})-[:IN_SCOPE]->(:Provision)-[:STATES]->(r)
              -[:QUOTES]->(q:Provision)
        WHERE r.review_status IN ['proposed', 'accepted']
        MATCH (a)-[:ABOUT]->(:Product)-[:DOCUMENTED_BY]->(d:Document)-[:HAS_SECTION]->(s:Section)
              -[e:EVIDENCES]->(r)
        WHERE d.valid_from <= $day
        RETURN r.uid AS requirement_id, q.regulation + ' ' + q.path AS provision,
               s.id AS section_id, s.label + ' ' + s.heading AS section,
               d.doc_key + ' v' + d.version AS document_version,
               d.valid_to IS NULL OR d.valid_to > $day AS valid_on_date,
               e.strength AS strength, e.status AS link_status, e.quote AS quote,
               e.rationale AS rationale,
               coalesce(e.provider + ':' + e.model, e.method, 'unknown') AS proposed_by,
               e.copied_from AS carried_over_from,
               [(s)-[:DESCRIBES]->(art:Artifact)<-[:SUPERSEDES]-(next:Artifact)
                WHERE next.valid_from <= $day
                | art.kind + ' ' + art.key + ' v' + art.version + ' (superseded '
                  + next.valid_from + ' by v' + next.version + ')'] AS stale
        ORDER BY q.uid, r.quote_start, s.id
        """,
        assessment=assessment,
        day=day.isoformat(),
        database_=db,
        routing_="r",
    )
    return [EvidenceRow(**dict(r)) for r in records]


def _evidence_text(label: str, strength: str, quote: str | None) -> str:
    return f"{label} ({strength})" + (f": “{quote}”" if quote else "")


def build_matrix(
    driver: Driver,
    db: str,
    assessment_id: str,
    day: date,
    rules: RuleSet,
    git_rev: str,
) -> Matrix:
    answer: AsOfAnswer = answer_as_of(driver, db, assessment_id, day, rules)
    records, _, _ = driver.execute_query(
        """
        MATCH (a:Assessment {id: $id})-[:ABOUT]->(p:Product)
        RETURN a.question AS question, a.assumptions AS assumptions,
               a.conclusion AS conclusion, p.name AS product
        """,
        id=assessment_id,
        database_=db,
        routing_="r",
    )
    if not records:
        raise ValueError(f"Assessment {assessment_id} is not in the graph.")
    head = records[0]
    details = _details(driver, db, [r.status.uid for r in answer.requirements])

    rows = []
    for item in answer.requirements:
        s = item.status
        d = details.get(s.uid, {})
        usable = [e for e in s.evidence if e.status != "rejected"]
        current_quotes = {e.quote for e in usable if e.valid}
        rows.append(
            MatrixRow(
                id=s.uid,
                regulation=s.regulation,
                provision=s.quoted_path,
                provision_id=d.get("provision_id", ""),
                actor=s.actor,
                modality=s.modality,
                statement=s.statement,
                source_quote=s.source_quote,
                status=s.status,
                evidence_current=[
                    _evidence_text(e.label, e.strength, e.quote) for e in usable if e.valid
                ],
                # Superseded evidence whose quote is also in a current version was not lost;
                # list only what the current documents no longer contain, and evidence that
                # describes a model/dataset version that has since been replaced (stale).
                evidence_superseded=[
                    _evidence_text(e.label, e.strength, e.quote)
                    + (f" [stale: describes {'; '.join(e.stale)}]" if e.stale else "")
                    for e in usable
                    if not e.valid and (e.stale or e.quote not in current_quotes)
                ],
                overlaps=d.get("overlaps", []),
                applies=item.applies,
                law_on_date=item.law,
                review_status=s.review_status,
                produced_by=d.get("produced_by") or "",
                text_version=d.get("text_version", ""),
                source_url=d.get("source_url", ""),
            )
        )
    app = answer.applicability
    applicability = None
    if app is not None:
        applicability = (
            f"{app.condition}: applies from {app.applies_from.isoformat()} "
            f"({app.provision}, text version {app.version}, rule {app.rule_id}); "
            f"{'applies' if app.applies else 'does not apply yet'} on {day.isoformat()}. "
            f"Quote: “{app.quote}”"
        )
    return Matrix(
        assessment_id=assessment_id,
        product=head["product"],
        question=head["question"],
        assumptions=list(head["assumptions"]),
        conclusion=head["conclusion"],
        day=day,
        law_in_force=[f"{v.regulation}: {v.celex} ({v.kind})" for v in answer.versions],
        documents=[f"{d.id} {d.title} (valid from {d.valid_from})" for d in answer.documents],
        applicability=applicability,
        generated_at=datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        git_rev=git_rev,
        rows=rows,
        evidence=_evidence_rows(driver, db, assessment_id, day),
        contradictions=[
            ContradictionRow(
                section_a=c.a_label,
                quote_a=c.quote_a,
                section_b=c.b_label,
                quote_b=c.quote_b,
                rationale=c.rationale,
                status=c.status,
                proposed_by=c.model,
            )
            for c in contradictions(driver, db, head["product"])
        ],
    )


# --- Excel ------------------------------------------------------------------------------------

STATUS_FILL = {
    "gap": "F8D7DA",
    "outdated": "FFE5CC",
    "partial": "FFF3CD",
    "covered": "D1E7DD",
    "not_assessed": "E2E3E5",
    "not_applicable": "F1F3F5",
}
HEADER_FILL = "0D3B66"
EDIT_FILL = "EAF2FF"  # columns the reviewer fills in
MAX_CELL = 32_000  # Excel's limit is 32,767 characters per cell


def _cell_text(value: Any) -> Any:
    if isinstance(value, list):
        value = "\n".join(str(v) for v in value)
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, str) and len(value) > MAX_CELL:
        return value[: MAX_CELL - 1] + "…"
    return value


def _put(ws, row: int, col: int, value: Any):
    """Write a value as data. Text that starts like a formula (=, +, -, @) is stored as a
    string, so text from documents or model output can never run as an Excel formula."""
    cell = ws.cell(row=row, column=col)
    value = _cell_text(value)
    cell.value = value
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        cell.data_type = "s"
    return cell


def _table(ws, headers: list[tuple[str, int]], rows: list[list[Any]], first_row: int = 1) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    for col, (name, width) in enumerate(headers, start=1):
        cell = _put(ws, first_row, col, name)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=HEADER_FILL)
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(col)].width = width
    for r, values in enumerate(rows, start=first_row + 1):
        for c, value in enumerate(values, start=1):
            _put(ws, r, c, value).alignment = Alignment(wrap_text=True, vertical="top")
    last = get_column_letter(len(headers))
    ws.auto_filter.ref = f"A{first_row}:{last}{first_row + max(len(rows), 1)}"
    ws.freeze_panes = ws.cell(row=first_row + 1, column=3)


def _print_setup(ws) -> None:
    """Landscape A4, all columns on one page width, header row repeated on every page."""
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    if ws.title != "Overview":
        ws.print_title_rows = "1:1"
    ws.oddFooter.center.text = "Research prototype, not legal or regulatory advice · &P / &N"


MATRIX_COLUMNS: list[tuple[str, int]] = [
    ("Requirement ID", 24),
    ("Regulation", 11),
    ("Provision", 16),
    ("Actor", 13),
    ("Modality", 9),
    ("Requirement", 50),
    ("Legal text (verbatim)", 50),
    ("Status", 13),
    ("Evidence in current documents", 50),
    ("Evidence lost: superseded document, or stale (describes a replaced model/dataset)", 40),
    ("Overlapping requirements (other regulation)", 34),
    ("Applies on date (AI Act rule)", 12),
    ("Legal text on date vs latest", 12),
    ("Requirement review status", 12),
    ("Extracted by", 22),
    ("Text version (CELEX)", 20),
    ("Source", 30),
    ("Reviewer decision", 16),
    ("Reviewer comment", 36),
    ("Owner", 14),
    ("Due date", 12),
]


def write_xlsx(matrix: Matrix, target: Path | BinaryIO) -> None:
    """Write the workbook to a path or a binary stream (e.g. a download buffer)."""
    from openpyxl import Workbook
    from openpyxl.formatting.rule import CellIsRule
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()

    # Overview -------------------------------------------------------------------------------
    ws = wb.active
    ws.title = "Overview"
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 110
    _put(ws, 1, 1, "Requirements traceability matrix").font = Font(bold=True, size=16)
    _put(ws, 2, 1, f"{matrix.product} · {matrix.assessment_id} · as of {matrix.day.isoformat()}")
    warn = _put(ws, 3, 1, DISCLAIMER)
    warn.font = Font(bold=True, color="9C0006")
    warn.alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells("A3:B3")
    ws.row_dimensions[3].height = 48
    meta: list[tuple[str, Any]] = [
        ("Question", matrix.question),
        ("Assumptions", matrix.assumptions),
        ("Conclusion", matrix.conclusion),
        ("Applicability on the date", matrix.applicability or "no curated rule"),
        ("Law in force on the date", matrix.law_in_force),
        ("Technical file on the date", matrix.documents),
        ("Generated", f"{matrix.generated_at}, code {matrix.git_rev}"),
        ("Product data", "Synthetic technical file, written for this research prototype."),
    ]
    row = 5
    for label, value in meta:
        _put(ws, row, 1, label).font = Font(bold=True)
        _put(ws, row, 2, value).alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(row=row, column=1).alignment = Alignment(vertical="top")
        row += 1
    row += 1
    _put(ws, row, 1, "Status").font = Font(bold=True)
    _put(ws, row, 2, "Requirements · meaning").font = Font(bold=True)
    for status, n in matrix.status_counts().items():
        row += 1
        _put(ws, row, 1, status).fill = PatternFill("solid", fgColor=STATUS_FILL[status])
        _put(ws, row, 2, f"{n} · {STATUS_MEANING[status]}")
    row += 2
    how = _put(ws, row, 1, "How to use")
    how.font = Font(bold=True)
    how.alignment = Alignment(vertical="top")
    _put(
        ws,
        row,
        2,
        "Work in the 'Traceability matrix' sheet: check each row against the legal text and "
        "the evidence quotes, then fill in the blue columns (decision, comment, owner, due "
        "date). 'Evidence links' lists every proposed link with its rationale and who proposed "
        "it; 'Contradictions' lists conflicting statements between documents.",
    ).alignment = Alignment(wrap_text=True)

    # Traceability matrix ------------------------------------------------------------------
    ws = wb.create_sheet("Traceability matrix")
    values = [
        [
            r.id,
            r.regulation,
            r.provision,
            r.actor,
            r.modality,
            r.statement,
            r.source_quote,
            r.status,
            r.evidence_current,
            r.evidence_superseded,
            r.overlaps,
            "–" if r.applies is None else r.applies,
            r.law_on_date,
            r.review_status,
            r.produced_by,
            r.text_version,
            r.source_url,
            None,
            None,
            None,
            None,
        ]
        for r in matrix.rows
    ]
    _table(ws, MATRIX_COLUMNS, values)
    last_row = len(values) + 1
    for r, item in enumerate(matrix.rows, start=2):
        if item.source_url.startswith("https://"):
            ws[f"Q{r}"].hyperlink = item.source_url
            ws[f"Q{r}"].style = "Hyperlink"
            ws[f"Q{r}"].alignment = Alignment(wrap_text=True, vertical="top")
    status_col = "H"
    for status, colour in STATUS_FILL.items():
        ws.conditional_formatting.add(
            f"{status_col}2:{status_col}{last_row}",
            CellIsRule(
                operator="equal",
                formula=[f'"{status}"'],
                fill=PatternFill("solid", fgColor=colour),
            ),
        )
    for col in "RSTU":
        ws[f"{col}1"].fill = PatternFill("solid", fgColor="1D4ED8")
        for r in range(2, last_row + 1):
            ws[f"{col}{r}"].fill = PatternFill("solid", fgColor=EDIT_FILL)
    decision = DataValidation(type="list", formula1=f'"{",".join(DECISIONS)}"', allow_blank=True)
    decision.error = "Choose one of: " + ", ".join(DECISIONS)
    ws.add_data_validation(decision)
    decision.add(f"R2:R{max(last_row, 2)}")
    due = DataValidation(type="date", allow_blank=True)
    ws.add_data_validation(due)
    due.add(f"U2:U{max(last_row, 2)}")
    for r in range(2, last_row + 1):
        ws[f"U{r}"].number_format = "yyyy-mm-dd"

    # Evidence links -------------------------------------------------------------------------
    ws = wb.create_sheet("Evidence links")
    _table(
        ws,
        [
            ("Requirement ID", 24),
            ("Provision", 18),
            ("Section ID", 20),
            ("Section", 36),
            ("Document version", 16),
            ("Valid on date", 10),
            ("Strength", 9),
            ("Link status", 11),
            ("Evidence quote", 50),
            ("Rationale", 50),
            ("Proposed by", 24),
            ("Carried over from", 20),
            ("Stale: describes a replaced model/dataset version", 34),
        ],
        [
            [
                e.requirement_id,
                e.provision,
                e.section_id,
                e.section,
                e.document_version,
                e.valid_on_date,
                e.strength,
                e.link_status,
                e.quote,
                e.rationale,
                e.proposed_by,
                e.carried_over_from,
                e.stale,
            ]
            for e in matrix.evidence
        ],
    )

    # Contradictions -------------------------------------------------------------------------
    ws = wb.create_sheet("Contradictions")
    _table(
        ws,
        [
            ("Section A", 18),
            ("Statement A", 50),
            ("Section B", 18),
            ("Statement B", 50),
            ("Why they conflict", 50),
            ("Status", 11),
            ("Proposed by", 20),
        ],
        [
            [c.section_a, c.quote_a, c.section_b, c.quote_b, c.rationale, c.status, c.proposed_by]
            for c in matrix.contradictions
        ],
    )

    for sheet in wb.worksheets:
        _print_setup(sheet)

    wb.properties.title = f"Traceability matrix {matrix.product} {matrix.assessment_id}"
    wb.properties.subject = DISCLAIMER
    if isinstance(target, Path):
        target.parent.mkdir(parents=True, exist_ok=True)
    wb.save(target)
