"""Build, check and store evidence-link and contradiction judgements."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from neo4j import Driver
from pydantic import BaseModel

from compliance_graph import prompts
from compliance_graph.evidence.candidates import RequirementCandidates, SectionPair
from compliance_graph.evidence.schema import ContradictionAnswer, EvidenceAnswer
from compliance_graph.extraction.quotes import is_verbatim
from compliance_graph.tasks import Task, TaskOutcome, item_line

EVIDENCE_PROMPTS = ("evidence_system", "evidence_user", "retry_feedback", "schema_section")
CONTRADICTION_PROMPTS = (
    "contradiction_system",
    "contradiction_user",
    "retry_feedback",
    "schema_section",
)


class RunInfo(BaseModel):
    run_id: str
    task: str
    provider: str
    model: str
    prompt_sha: str
    git_rev: str
    started_at: datetime


# --- evidence ------------------------------------------------------------------------------


def _labels(candidate: RequirementCandidates) -> dict[str, Any]:
    return {f"S{i}": s for i, s in enumerate(candidate.sections, start=1)}


def evidence_problems(answer: EvidenceAnswer, candidate: RequirementCandidates) -> list[str]:
    labels = _labels(candidate)
    problems = []
    seen = [j.section for j in answer.judgements]
    missing = [label for label in labels if label not in seen]
    unknown = [label for label in seen if label not in labels]
    duplicate = sorted({label for label in seen if seen.count(label) > 1})
    if missing:
        problems.append(f"judgements are missing for {', '.join(missing)}")
    if unknown:
        problems.append(f"unknown section labels {', '.join(unknown)}; use {', '.join(labels)}")
    if duplicate:
        problems.append(f"more than one judgement for {', '.join(duplicate)}")
    for i, j in enumerate(answer.judgements):
        section = labels.get(j.section)
        if section is None:
            continue
        if j.verdict == "none":
            if j.quote is not None:
                problems.append(
                    f"judgements[{i}] ({j.section}) has verdict none: set quote to null"
                )
        elif not j.quote or not is_verbatim(j.quote, section.text):
            problems.append(
                f"judgements[{i}].quote is not a verbatim substring of {j.section}: "
                f"{(j.quote or '')[:160]!r}"
            )
    return problems


def evidence_task(candidate: RequirementCandidates, product: str) -> Task[EvidenceAnswer]:
    sections = "\n\n".join(
        f"[{label}] {s.label} — {s.heading}\n<<<\n{s.text}\n>>>"
        for label, s in _labels(candidate).items()
    )
    user = prompts.render(
        "evidence_user",
        item_line=item_line(candidate.uid),
        product=product,
        regulation=candidate.regulation,
        quoted_path=candidate.quoted_path,
        actor=candidate.actor,
        modality=candidate.modality,
        statement=candidate.statement,
        source_quote=candidate.source_quote,
        sections=sections,
    )
    return Task(
        key=candidate.uid,
        system=prompts.load("evidence_system"),
        user=user,
        model=EvidenceAnswer,
        check=lambda a: evidence_problems(a, candidate),
    )


def evidence_links(
    candidates: list[RequirementCandidates], outcomes: list[TaskOutcome[EvidenceAnswer]]
) -> list[dict[str, Any]]:
    by_uid = {c.uid: c for c in candidates}
    links = []
    for outcome in outcomes:
        if outcome.value is None:
            continue
        labels = _labels(by_uid[outcome.key])
        for j in outcome.value.judgements:
            if j.verdict == "none":
                continue
            links.append(
                {
                    "requirement": outcome.key,
                    "section": labels[j.section].id,
                    "strength": j.verdict,
                    "quote": j.quote,
                    "rationale": j.rationale,
                    "confidence": j.confidence,
                    "retrieval_score": labels[j.section].score,
                }
            )
    return links


def store_evidence(
    driver: Driver,
    database: str,
    run: RunInfo,
    outcomes: list[TaskOutcome[EvidenceAnswer]],
    links: list[dict[str, Any]],
) -> dict[str, int]:
    """Create EVIDENCES links (status proposed). Existing links, reviewed or not, are kept."""
    now = datetime.now(UTC).isoformat()
    judged = [{"uid": o.key, "ok": o.value is not None, "error": o.error} for o in outcomes]
    _store_run(driver, database, run, now)
    driver.execute_query(
        """
        MATCH (run:JudgingRun {run_id: $run_id})
        UNWIND $judged AS j
        MATCH (r:Requirement {uid: j.uid})
        MERGE (run)-[e:JUDGED]->(r)
        SET e.ok = j.ok, e.error = j.error
        """,
        run_id=run.run_id,
        judged=judged,
        database_=database,
    )
    records, _, _ = driver.execute_query(
        """
        UNWIND $links AS l
        MATCH (d:Document)-[:HAS_SECTION]->(s:Section {id: l.section})
        MATCH (r:Requirement {uid: l.requirement})
        MERGE (s)-[e:EVIDENCES]->(r)
          ON CREATE SET e.status = 'proposed', e.strength = l.strength, e.quote = l.quote,
            e.rationale = l.rationale, e.confidence = l.confidence,
            e.retrieval_score = l.retrieval_score, e.method = 'llm',
            e.provider = $provider, e.model = $model, e.run_id = $run_id,
            e.valid_from = d.valid_from, e.valid_to = d.valid_to, e.recorded_at = $now,
            e.reviewed_by = null, e.is_new = true
        WITH e, coalesce(e.is_new, false) AS created
        REMOVE e.is_new
        RETURN sum(CASE WHEN created THEN 1 ELSE 0 END) AS created
        """,
        links=links,
        provider=run.provider,
        model=run.model,
        run_id=run.run_id,
        now=now,
        database_=database,
    )
    carried = carry_evidence_to_identical_sections(driver, database)
    return {
        "judged": len(judged),
        "links": len(links),
        "new": records[0]["created"],
        "carried_over": carried,
    }


def carry_evidence_to_identical_sections(driver: Driver, database: str) -> int:
    """Copy evidence links to sections with the same text in other versions of the same
    document. Retrieval collapses unchanged sections onto the current version, so without
    this an older version would look unevidenced for text it shares with the current one.
    Copies record where they come from and are never treated as independent judgements."""
    now = datetime.now(UTC).isoformat()
    records, _, _ = driver.execute_query(
        """
        MATCH (p:Product)-[:DOCUMENTED_BY]->(:Document)-[:HAS_SECTION]->(s1:Section)
              -[e:EVIDENCES]->(r:Requirement)
        WHERE e.copied_from IS NULL
        MATCH (p)-[:DOCUMENTED_BY]->(d2:Document)-[:HAS_SECTION]->(s2:Section)
        WHERE s2.doc_key = s1.doc_key AND s2.text_sha256 = s1.text_sha256 AND s2 <> s1
          AND NOT (s2)-[:EVIDENCES]->(r)
        CREATE (s2)-[c:EVIDENCES]->(r)
        SET c = properties(e), c.copied_from = s1.id,
            c.method = 'identical text in another version of the document',
            c.valid_from = d2.valid_from, c.valid_to = d2.valid_to, c.recorded_at = $now
        RETURN count(c) AS n
        """,
        now=now,
        database_=database,
    )
    return records[0]["n"]


# --- contradictions ------------------------------------------------------------------------


def contradiction_problems(answer: ContradictionAnswer, pair: SectionPair) -> list[str]:
    if not answer.contradicts:
        if answer.quote_a is not None or answer.quote_b is not None:
            return ["contradicts is false: set quote_a and quote_b to null"]
        return []
    problems = []
    if not answer.quote_a or not is_verbatim(answer.quote_a, pair.a.text):
        problems.append(f"quote_a is not a verbatim substring of section A: {answer.quote_a!r}")
    if not answer.quote_b or not is_verbatim(answer.quote_b, pair.b.text):
        problems.append(f"quote_b is not a verbatim substring of section B: {answer.quote_b!r}")
    return problems


def contradiction_task(pair: SectionPair, product: str) -> Task[ContradictionAnswer]:
    user = prompts.render(
        "contradiction_user",
        item_line=item_line(pair.key),
        product=product,
        label_a=pair.a.label,
        heading_a=pair.a.heading,
        text_a=pair.a.text,
        label_b=pair.b.label,
        heading_b=pair.b.heading,
        text_b=pair.b.text,
    )
    return Task(
        key=pair.key,
        system=prompts.load("contradiction_system"),
        user=user,
        model=ContradictionAnswer,
        check=lambda a: contradiction_problems(a, pair),
    )


def store_contradictions(
    driver: Driver,
    database: str,
    run: RunInfo,
    outcomes: list[TaskOutcome[ContradictionAnswer]],
) -> dict[str, int]:
    now = datetime.now(UTC).isoformat()
    _store_run(driver, database, run, now)
    found = []
    for o in outcomes:
        if o.value is not None and o.value.contradicts:
            a, b = o.key.split("|")
            found.append(
                {
                    "a": a,
                    "b": b,
                    "quote_a": o.value.quote_a,
                    "quote_b": o.value.quote_b,
                    "rationale": o.value.rationale,
                    "confidence": o.value.confidence,
                }
            )
    driver.execute_query(
        """
        UNWIND $found AS f
        MATCH (a:Section {id: f.a}), (b:Section {id: f.b})
        MERGE (a)-[c:CONTRADICTS]->(b)
          ON CREATE SET c.status = 'proposed', c.quote_a = f.quote_a, c.quote_b = f.quote_b,
            c.rationale = f.rationale, c.confidence = f.confidence, c.method = 'llm',
            c.provider = $provider, c.model = $model, c.run_id = $run_id,
            c.recorded_at = $now, c.reviewed_by = null
        """,
        found=found,
        provider=run.provider,
        model=run.model,
        run_id=run.run_id,
        now=now,
        database_=database,
    )
    checked = sum(1 for o in outcomes if o.value is not None)
    return {"pairs": len(outcomes), "checked": checked, "contradictions": len(found)}


def _store_run(driver: Driver, database: str, run: RunInfo, now: str) -> None:
    driver.execute_query(
        """
        MERGE (run:JudgingRun {run_id: $run_id})
          ON CREATE SET run.recorded_at = $now
        SET run.task = $task, run.provider = $provider, run.model = $model,
            run.prompt_sha = $prompt_sha, run.git_rev = $git_rev, run.started_at = $started
        """,
        run_id=run.run_id,
        task=run.task,
        provider=run.provider,
        model=run.model,
        prompt_sha=run.prompt_sha,
        git_rev=run.git_rev,
        started=run.started_at.isoformat(),
        now=now,
        database_=database,
    )
