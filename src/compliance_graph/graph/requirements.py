"""Write extraction runs and requirements to Neo4j; idempotent via MERGE on uids."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from neo4j import Driver

from compliance_graph.extraction.extractor import ExtractionRunRecord


def store_extraction_run(driver: Driver, database: str, record: ExtractionRunRecord) -> dict:
    processed = [
        {"uid": u.provision_uid, "unit_uid": u.unit_uid, "n": len(u.requirements), "err": u.error}
        for u in record.units
    ]
    requirements = [r.model_dump() for r in record.requirements]
    now = datetime.now(UTC).isoformat()
    with driver.session(database=database) as session:
        session.execute_write(_write_run, record, processed)
        created = session.execute_write(_write_requirements, record, requirements, now)
    return {"requirements": len(requirements), "new": created, "units": len(processed)}


def _write_run(tx: Any, record: ExtractionRunRecord, processed: list[dict]) -> None:
    tx.run(
        """
        MERGE (run:ExtractionRun {run_id: $run_id})
        SET run.regulation = $regulation, run.celex = $celex, run.provider = $provider,
            run.model = $model, run.prompt_version = $prompt_version,
            run.prompt_sha = $prompt_sha, run.git_rev = $git_rev,
            run.started_at = $started_at, run.finished_at = $finished_at,
            run.n_units = $n_units, run.n_failed = $n_failed
        WITH run
        UNWIND $processed AS u
        MATCH (p:Provision {uid: u.uid})
        MERGE (run)-[e:PROCESSED {unit_uid: u.unit_uid}]->(p)
        SET e.requirements = u.n, e.error = u.err
        """,
        run_id=record.run_id,
        regulation=record.regulation_key,
        celex=record.celex,
        provider=record.provider,
        model=record.model,
        prompt_version=record.prompt_version,
        prompt_sha=record.prompt_sha,
        git_rev=record.git_rev,
        started_at=record.started_at.isoformat(),
        finished_at=record.finished_at.isoformat() if record.finished_at else None,
        n_units=len(record.units),
        n_failed=len(record.failures),
        processed=processed,
    ).consume()


def _write_requirements(
    tx: Any, record: ExtractionRunRecord, requirements: list[dict], now: str
) -> int:
    result = tx.run(
        """
        MATCH (run:ExtractionRun {run_id: $run_id})
        UNWIND $requirements AS r
        MATCH (unit:Provision {uid: r.provision_uid})
        MATCH (quoted:Provision {uid: r.quoted_provision_uid})
        MERGE (req:Requirement {uid: r.uid})
          ON CREATE SET
            req.statement = r.statement, req.actor = r.actor,
            req.actor_explicit = r.actor_explicit, req.modality = r.modality,
            req.source_quote = r.source_quote, req.quote_start = r.quote_start,
            req.quote_end = r.quote_end, req.unit_uid = r.unit_uid,
            req.references_text = r.references, req.extraction_method = 'llm',
            req.provider = $provider, req.model = $model, req.review_status = 'proposed',
            req.created_at = $now, req.recorded_at = $now, req.is_new = true
        MERGE (unit)-[:STATES]->(req)
        MERGE (req)-[:QUOTES]->(quoted)
        MERGE (req)-[:EXTRACTED_IN]->(run)
        WITH req, r
        CALL (req, r) {
          WITH req, r WHERE r.actor_basis_uid IS NOT NULL
          MATCH (basis:Provision {uid: r.actor_basis_uid})
          MERGE (req)-[:ACTOR_BASIS]->(basis)
        }
        WITH req, coalesce(req.is_new, false) AS created
        REMOVE req.is_new
        RETURN sum(CASE WHEN created THEN 1 ELSE 0 END) AS created
        """,
        run_id=record.run_id,
        provider=record.provider,
        model=record.model,
        requirements=requirements,
        now=now,
    )
    return result.single()["created"]
