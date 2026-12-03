""" "As of" answers: the law and the technical file as they stood on a given date.

Valid time throughout: regulation text versions (OJ publication / consolidation dates),
application dates (curated rules quoting the version in force), and document versions
(valid_from/valid_to of the technical file). Requirements were extracted from the latest text,
so each one is also checked against the text in force on the date.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Literal

from neo4j import Driver
from pydantic import BaseModel

from compliance_graph.analysis.gaps import RequirementStatus, requirement_statuses
from compliance_graph.legal.applicability import RuleSet, covers, rule_in_force

LawState = Literal["same", "changed", "not_in_text"]


class VersionInForce(BaseModel):
    regulation: str
    celex_base: str
    celex: str
    kind: str
    valid_from: str
    valid_to: str | None


class Applicability(BaseModel):
    condition: str
    rule_id: str
    version: str
    provision: str
    quote: str
    applies_from: date
    applies: bool
    note: str | None


class RequirementAsOf(BaseModel):
    status: RequirementStatus
    law: LawState  # its legal text in the version in force on the date vs the latest text
    applies: bool | None  # None: no curated application rule for this regulation


class DocumentAsOf(BaseModel):
    id: str
    title: str
    version: str
    valid_from: str
    valid_to: str | None


class AsOfAnswer(BaseModel):
    day: date
    versions: list[VersionInForce]
    applicability: Applicability | None
    documents: list[DocumentAsOf]
    requirements: list[RequirementAsOf]


def versions_in_force(driver: Driver, database: str, day: date) -> list[VersionInForce]:
    records, _, _ = driver.execute_query(
        """
        MATCH (r:Regulation)-[:HAS_VERSION]->(v:RegulationVersion)
        WHERE v.valid_from <= $day AND (v.valid_to IS NULL OR v.valid_to > $day)
        RETURN r.short_name AS regulation, r.celex_base AS celex_base, v.celex AS celex,
               v.kind AS kind, v.valid_from AS valid_from, v.valid_to AS valid_to
        ORDER BY regulation
        """,
        day=day.isoformat(),
        database_=database,
        routing_="r",
    )
    return [VersionInForce(**dict(r)) for r in records]


def answer_as_of(
    driver: Driver,
    database: str,
    assessment: str,
    day: date,
    rules: RuleSet,
    condition_key: str = "art_6_1",
) -> AsOfAnswer:
    versions = versions_in_force(driver, database, day)
    by_name = {v.regulation: v for v in versions}

    applicability = None
    ai_act = by_name.get("AI Act")
    rule = rule_in_force(rules, ai_act.celex, condition_key) if ai_act else None
    if rule is not None:
        applicability = Applicability(
            condition=rule.condition,
            rule_id=rule.id,
            version=rule.version,
            provision=rule.provision,
            quote=rule.quote,
            applies_from=rule.applies_from,
            applies=day >= rule.applies_from,
            note=rule.note,
        )

    records, _, _ = driver.execute_query(
        """
        MATCH (:Assessment {id: $assessment})-[:IN_SCOPE]->(unit:Provision)-[:STATES]->(r)
        MATCH (r)-[:QUOTES]->(q:Provision)
        OPTIONAL MATCH (art:Provision {kind: 'article'})-[:HAS_PART*0..]->(unit)
        WITH r, q, unit, art, $in_force[unit.regulation] AS celex_then
        OPTIONAL MATCH (old:Provision {celex: celex_then, canonical_id: q.canonical_id})
        RETURN r.uid AS uid, q.canonical_id AS canonical_id, art.division AS division,
               CASE WHEN old IS NULL THEN 'not_in_text'
                    WHEN old.text_sha256 = q.text_sha256 THEN 'same'
                    ELSE 'changed' END AS law
        """,
        assessment=assessment,
        in_force={v.regulation: v.celex for v in versions},
        database_=database,
        routing_="r",
    )
    law = {r["uid"]: r for r in records}

    docs, _, _ = driver.execute_query(
        """
        MATCH (:Assessment {id: $assessment})-[:ABOUT]->(:Product)-[:DOCUMENTED_BY]->
              (d:Document)
        WHERE d.valid_from <= $day AND (d.valid_to IS NULL OR d.valid_to > $day)
        RETURN d.id AS id, d.title AS title, d.version AS version, d.valid_from AS valid_from,
               d.valid_to AS valid_to
        ORDER BY id
        """,
        assessment=assessment,
        day=day.isoformat(),
        database_=database,
        routing_="r",
    )
    requirements = []
    for status in requirement_statuses(driver, database, assessment, as_of=day):
        info = law.get(status.uid)
        applies = None
        if rule is not None and status.regulation == "AI Act" and info is not None:
            applies = applicability.applies and covers(  # type: ignore[union-attr]
                rule, status.canonical_id, info["division"]
            )
        requirements.append(
            RequirementAsOf(
                status=status,
                law=info["law"] if info else "not_in_text",
                applies=applies,
            )
        )
    return AsOfAnswer(
        day=day,
        versions=versions,
        applicability=applicability,
        documents=[DocumentAsOf(**dict(d)) for d in docs],
        requirements=requirements,
    )


def render_as_of(answer: AsOfAnswer) -> str:
    lines = [
        f"# As of {answer.day.isoformat()}",
        "",
        "> Research prototype, not legal advice. Consolidated texts have no legal effect.",
        "",
        "## Law in force (text versions)",
        "",
    ]
    if not answer.versions:
        lines.append("No ingested text version was in force on this date.")
    for v in answer.versions:
        until = v.valid_to or "today"
        lines.append(f"- {v.regulation}: `{v.celex}` ({v.kind}, from {v.valid_from} until {until})")
    lines += ["", "## Application of the AI Act requirements for this product", ""]
    a = answer.applicability
    if a is None:
        lines.append("No curated application rule for the text in force on this date.")
    else:
        state = "apply" if a.applies else "do not apply yet"
        lines += [
            f"Condition: {a.condition}. In the text in force (`{a.version}`, {a.provision}), "
            f"Chapter III Sections 1–3 {state} on this date: they apply from "
            f"**{a.applies_from.isoformat()}**.",
            f"> “{a.quote}”",
        ]
        if a.note:
            lines.append(f"\nNote: {a.note}")
    lines += ["", "## Technical-file documents valid on this date", ""]
    for d in answer.documents:
        lines.append(f"- {d.id} {d.title} (from {d.valid_from}, until {d.valid_to or 'today'})")
    counts = Counter(r.status.status for r in answer.requirements)
    law = Counter(r.law for r in answer.requirements)
    applies = Counter(str(r.applies) for r in answer.requirements)
    lines += [
        "",
        "## Assessed requirements on this date",
        "",
        "Evidence status (documents valid on this date): "
        + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())),
        "",
        f"Legal text compared with today's: same {law['same']}, changed {law['changed']}, "
        f"not in the text then {law['not_in_text']}.",
        f"Applicable on this date (AI Act, per the rule above): {applies['True']} yes, "
        f"{applies['False']} not yet; MDR requirements: application rules not ingested "
        f"({applies['None']}).",
        "",
    ]
    differing = [r for r in answer.requirements if r.law != "same"]
    if differing:
        lines += ["| Requirement (today's text) | Provision | Text on this date |", "|---|---|---|"]
        for r in differing:
            lines.append(
                f"| {r.status.statement[:110]} | {r.status.regulation} {r.status.quoted_path} | "
                f"{r.law} |"
            )
        lines.append("")
    return "\n".join(lines)
