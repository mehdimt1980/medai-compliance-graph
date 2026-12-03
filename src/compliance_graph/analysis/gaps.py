"""Gap, outdated-evidence and contradiction analysis over the graph (read-only queries).

Status of each in-scope requirement (requirements that were rejected or superseded in review
are excluded; rejected evidence links are ignored):

- covered       a section of a *current* document fully evidences it
- partial       only partial evidence in current documents
- outdated      evidence exists only in superseded document versions, or only in sections that
                describe a model/dataset version that has since been superseded (stale)
- gap           judged, and no evidence in any version
- not_assessed  never judged by an evidence-linking run (so no claim either way)
- not_applicable the assessment does not apply it to this product: a duty of another party
                (e.g. the Commission) or a permission ("may"), see Assessment.applies_to
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from neo4j import Driver
from pydantic import BaseModel

Status = Literal["covered", "partial", "outdated", "gap", "not_assessed", "not_applicable"]
STATUS_ORDER: tuple[Status, ...] = (
    "gap",
    "outdated",
    "partial",
    "covered",
    "not_assessed",
    "not_applicable",
)


class EvidenceRef(BaseModel):
    section: str
    label: str
    heading: str
    strength: str
    quote: str | None
    rationale: str | None
    status: str
    current: bool
    superseded_by: str | None
    # Model/dataset versions this section describes that were superseded by the date, e.g.
    # "model note-generator v1.0 (superseded 2026-11-01 by v1.1)": the evidence is stale.
    stale: list[str] = []

    @property
    def valid(self) -> bool:
        """Evidence about what is deployed: a current document, describing current versions."""
        return self.current and not self.stale


class RequirementStatus(BaseModel):
    uid: str
    regulation: str
    unit_path: str
    quoted_path: str
    canonical_id: str
    statement: str
    source_quote: str
    actor: str
    modality: str
    review_status: str
    judged: bool
    applicable: bool
    evidence: list[EvidenceRef]
    status: Status


class Contradiction(BaseModel):
    a: str
    a_label: str
    b: str
    b_label: str
    quote_a: str | None
    quote_b: str | None
    rationale: str | None
    status: str
    model: str | None


def classify(judged: bool, evidence: list[EvidenceRef], applicable: bool = True) -> Status:
    if not applicable:
        return "not_applicable"
    if not judged:
        return "not_assessed"
    usable = [e for e in evidence if e.status != "rejected"]
    if any(e.valid and e.strength == "full" for e in usable):
        return "covered"
    if any(e.valid for e in usable):
        return "partial"
    if usable:
        return "outdated"
    return "gap"


def requirement_statuses(
    driver: Driver, database: str, assessment: str, as_of: date | None = None
) -> list[RequirementStatus]:
    """Statuses now, or as of a past date (valid time): evidence then counts only if its
    document version had been issued by that date, and is current if it was still valid."""
    records, _, _ = driver.execute_query(
        """
        MATCH (a:Assessment {id: $assessment})-[scope:IN_SCOPE]->(unit:Provision)
              -[:STATES]->(r:Requirement)
        WHERE r.review_status IN ['proposed', 'accepted']
        MATCH (r)-[:QUOTES]->(q:Provision)
        OPTIONAL MATCH (run:JudgingRun)-[:JUDGED {ok: true}]->(r)
        WITH a, scope, unit, r, q, count(run) > 0 AS judged
        OPTIONAL MATCH (a)-[:ABOUT]->(:Product)-[:DOCUMENTED_BY]->(d:Document)
                       -[:HAS_SECTION]->(s:Section)-[e:EVIDENCES]->(r)
        WHERE $day IS NULL OR d.valid_from <= $day
        OPTIONAL MATCH (newer:Document)-[:SUPERSEDES]->(d)
        WHERE $day IS NULL OR newer.valid_from <= $day
        WITH a, scope, unit, r, q, judged,
             collect(CASE WHEN s IS NULL THEN NULL ELSE {
               section: s.id, label: s.label, heading: s.heading, strength: e.strength,
               quote: e.quote, rationale: e.rationale, status: e.status,
               current: d.valid_to IS NULL OR ($day IS NOT NULL AND d.valid_to > $day),
               superseded_by: newer.id,
               stale: [(s)-[:DESCRIBES]->(art:Artifact)<-[:SUPERSEDES]-(next:Artifact)
                       WHERE $day IS NULL OR next.valid_from <= $day
                       | art.kind + ' ' + art.key + ' v' + art.version + ' (superseded '
                         + next.valid_from + ' by v' + next.version + ')']} END) AS evidence
        RETURN r.uid AS uid, unit.regulation AS regulation, unit.path AS unit_path,
               q.path AS quoted_path, q.canonical_id AS canonical_id,
               r.statement AS statement, r.source_quote AS source_quote, r.actor AS actor,
               r.modality AS modality, r.review_status AS review_status, judged, evidence,
               r.actor IN a.applicable_actors AND r.modality IN a.applicable_modalities
                 AS applicable
        ORDER BY scope.order, r.quote_start
        """,
        assessment=assessment,
        day=as_of.isoformat() if as_of else None,
        database_=database,
        routing_="r",
    )
    out = []
    for rec in records:
        data = dict(rec)
        evidence = [EvidenceRef(**e) for e in data.pop("evidence")]
        out.append(
            RequirementStatus(
                **data,
                evidence=evidence,
                status=classify(data["judged"], evidence, data["applicable"]),
            )
        )
    return out


def contradictions(driver: Driver, database: str, product: str) -> list[Contradiction]:
    records, _, _ = driver.execute_query(
        """
        MATCH (:Product {name: $product})-[:DOCUMENTED_BY]->(:Document)-[:HAS_SECTION]->(a)
        MATCH (a:Section)-[c:CONTRADICTS]->(b:Section)
        WHERE c.status <> 'rejected'
        RETURN a.id AS a, a.label AS a_label, b.id AS b, b.label AS b_label,
               c.quote_a AS quote_a, c.quote_b AS quote_b, c.rationale AS rationale,
               c.status AS status, c.model AS model
        ORDER BY a, b
        """,
        product=product,
        database_=database,
        routing_="r",
    )
    return [Contradiction(**dict(r)) for r in records]
