"""Compare two versions of a technical-file document and the evidence impact of the change."""

from __future__ import annotations

from typing import Literal

from neo4j import Driver
from pydantic import BaseModel

from compliance_graph.product.documents import ProductDocument

SectionChange = Literal["unchanged", "changed", "added", "removed"]


class SectionDiff(BaseModel):
    heading: str
    change: SectionChange
    old: str | None  # section label in the old version
    new: str | None


class EvidenceImpact(BaseModel):
    requirement: str
    provision: str
    statement: str
    lost: bool  # evidenced by the old version, not by the new one


class DocumentDiff(BaseModel):
    doc_key: str
    old_version: str
    new_version: str
    change_note: str | None
    sections: list[SectionDiff]
    impact: list[EvidenceImpact]


def _key(heading: str) -> str:
    return " ".join(heading.lower().split())


def diff_sections(old: ProductDocument, new: ProductDocument) -> list[SectionDiff]:
    """Sections are matched by heading, so renumbering alone is not a change."""
    if old.doc_key != new.doc_key:
        raise ValueError("Can only compare versions of the same document")
    old_by = {_key(s.heading): s for s in old.sections}
    new_by = {_key(s.heading): s for s in new.sections}
    out = []
    for s in new.sections:
        before = old_by.get(_key(s.heading))
        if before is None:
            out.append(SectionDiff(heading=s.heading, change="added", old=None, new=s.label))
        else:
            change: SectionChange = (
                "unchanged" if before.text_sha256 == s.text_sha256 else "changed"
            )
            out.append(SectionDiff(heading=s.heading, change=change, old=before.label, new=s.label))
    for s in old.sections:
        if _key(s.heading) not in new_by:
            out.append(SectionDiff(heading=s.heading, change="removed", old=s.label, new=None))
    return out


def evidence_impact(
    driver: Driver, database: str, old_id: str, new_id: str
) -> list[EvidenceImpact]:
    records, _, _ = driver.execute_query(
        """
        MATCH (d:Document)-[:HAS_SECTION]->(:Section)-[e:EVIDENCES]->(r:Requirement)
        WHERE d.id IN [$old, $new] AND e.status <> 'rejected'
        WITH r, collect(DISTINCT d.id) AS docs
        WHERE size(docs) = 1
        MATCH (r)-[:QUOTES]->(q:Provision)
        RETURN r.uid AS requirement, q.regulation + ' ' + q.path AS provision,
               r.statement AS statement, docs[0] = $old AS lost
        ORDER BY lost DESC, provision
        """,
        old=old_id,
        new=new_id,
        database_=database,
        routing_="r",
    )
    return [EvidenceImpact(**dict(r)) for r in records]


def render_document_diff(diff: DocumentDiff) -> str:
    lines = [
        f"# {diff.doc_key}: version {diff.old_version} → {diff.new_version}",
        "",
        f"Change note: {diff.change_note or '(none)'}",
        "",
        "| Section | Change | Old | New |",
        "|---|---|---|---|",
    ]
    for s in diff.sections:
        lines.append(f"| {s.heading} | {s.change} | {s.old or '–'} | {s.new or '–'} |")
    lost = [i for i in diff.impact if i.lost]
    gained = [i for i in diff.impact if not i.lost]
    lines += ["", f"## Evidence impact: {len(lost)} lost, {len(gained)} gained", ""]
    for i in lost:
        lines.append(f"- **lost** {i.provision}: {i.statement}")
    for i in gained:
        lines.append(f"- gained {i.provision}: {i.statement}")
    return "\n".join(lines) + "\n"
