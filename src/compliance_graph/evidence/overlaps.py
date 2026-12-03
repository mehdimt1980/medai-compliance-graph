"""AI Act <-> MDR requirement overlaps: vector candidates, LLM judgement, OVERLAPS_WITH links."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from neo4j import Driver
from pydantic import BaseModel, ConfigDict, Field

from compliance_graph import prompts
from compliance_graph.evaluation.embeddings import Embedder
from compliance_graph.evidence.judging import RunInfo, _store_run
from compliance_graph.tasks import Task, TaskOutcome, item_line

OVERLAP_PROMPTS = ("overlap_system", "overlap_user", "retry_feedback", "schema_section")
Relation = Literal["equivalent", "overlapping", "related", "none"]
STORED_RELATIONS = ("equivalent", "overlapping", "related")


class OverlapAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relation: Relation
    rationale: str = Field(min_length=5, max_length=600)
    confidence: float = Field(ge=0.0, le=1.0)


@dataclass(frozen=True)
class RequirementRef:
    uid: str
    regulation: str
    canonical_id: str
    path: str
    actor: str
    statement: str
    quote: str


@dataclass(frozen=True)
class OverlapPair:
    ai: RequirementRef
    mdr: RequirementRef
    score: float

    @property
    def key(self) -> str:
        return f"{self.ai.uid}|{self.mdr.uid}"


_REF = """r.uid AS uid, unit.regulation AS regulation, q.canonical_id AS canonical_id,
          q.path AS path, r.actor AS actor, r.statement AS statement, r.source_quote AS quote"""


def embed_requirements(driver: Driver, database: str, regulation: str, embedder: Embedder) -> int:
    """Embed every live requirement of ``regulation`` that lacks a current embedding."""
    records, _, _ = driver.execute_query(
        """
        MATCH (unit:Provision {regulation: $regulation})-[:STATES]->(r:Requirement)
        WHERE r.review_status IN ['proposed', 'accepted']
          AND (r.embedding_model IS NULL OR r.embedding_model <> $model)
        RETURN DISTINCT r.uid AS uid, r.statement AS text
        """,
        regulation=regulation,
        model=embedder.name,
        database_=database,
    )
    if not records:
        return 0
    vectors = embedder.embed([r["text"] for r in records], prefix="query: ")
    driver.execute_query(
        """
        UNWIND $rows AS row
        MATCH (r:Requirement {uid: row.uid})
        CALL db.create.setNodeVectorProperty(r, 'embedding', row.vector)
        SET r.embedding_model = $model
        """,
        rows=[{"uid": r["uid"], "vector": v} for r, v in zip(records, vectors, strict=True)],
        model=embedder.name,
        database_=database,
    )
    return len(records)


def overlap_candidates(driver: Driver, database: str, assessment: str, k: int) -> list[OverlapPair]:
    """Top-k MDR requirements (any provision) for each applicable in-scope AI Act one."""
    records, _, _ = driver.execute_query(
        f"""
        MATCH (a:Assessment {{id: $assessment}})-[:IN_SCOPE]->(unit:Provision)
              -[:STATES]->(r:Requirement)
        WHERE unit.regulation = 'AI Act'
        WITH a, unit, r
        WHERE r.review_status IN ['proposed', 'accepted']
          AND r.actor IN a.applicable_actors AND r.modality IN a.applicable_modalities
        MATCH (r)-[:QUOTES]->(q:Provision)
        CALL db.index.vector.queryNodes('requirement_embedding', $fetch, r.embedding)
          YIELD node, score
        MATCH (munit:Provision {{regulation: 'MDR'}})-[:STATES]->(node)-[:QUOTES]->(mq:Provision)
        WHERE node.review_status IN ['proposed', 'accepted']
        WITH r, unit, q, node, munit, mq, score ORDER BY score DESC
        WITH r, unit, q, collect({{uid: node.uid, regulation: munit.regulation,
             canonical_id: mq.canonical_id, path: mq.path, actor: node.actor,
             statement: node.statement, quote: node.source_quote, score: score}})[..$k] AS top
        RETURN {_REF}, top
        ORDER BY unit.uid, r.quote_start
        """,
        assessment=assessment,
        fetch=300,  # AI Act neighbours crowd out MDR ones; fetch broadly, then filter
        k=k,
        database_=database,
        routing_="r",
    )
    pairs = []
    for rec in records:
        data = dict(rec)
        top = data.pop("top")
        ai = RequirementRef(**data)
        for t in top:
            score = t.pop("score")
            pairs.append(OverlapPair(ai=ai, mdr=RequirementRef(**t), score=score))
    return pairs


def overlap_task(pair: OverlapPair) -> Task[OverlapAnswer]:
    user = prompts.render(
        "overlap_user",
        item_line=item_line(pair.key),
        ai_path=pair.ai.path,
        ai_actor=pair.ai.actor,
        ai_statement=pair.ai.statement,
        ai_quote=pair.ai.quote,
        mdr_path=pair.mdr.path,
        mdr_actor=pair.mdr.actor,
        mdr_statement=pair.mdr.statement,
        mdr_quote=pair.mdr.quote,
    )
    return Task(
        key=pair.key,
        system=prompts.load("overlap_system"),
        user=user,
        model=OverlapAnswer,
        check=lambda a: [],
    )


def store_overlaps(
    driver: Driver,
    database: str,
    run: RunInfo,
    pairs: list[OverlapPair],
    outcomes: list[TaskOutcome[OverlapAnswer]],
) -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    _store_run(driver, database, run, now)
    scores = {p.key: p.score for p in pairs}
    found = [
        {
            "ai": o.key.split("|")[0],
            "mdr": o.key.split("|")[1],
            "relation": o.value.relation,
            "rationale": o.value.rationale,
            "confidence": o.value.confidence,
            "score": scores.get(o.key),
        }
        for o in outcomes
        if o.value is not None and o.value.relation in STORED_RELATIONS
    ]
    driver.execute_query(
        """
        UNWIND $found AS f
        MATCH (a:Requirement {uid: f.ai}), (m:Requirement {uid: f.mdr})
        MERGE (a)-[o:OVERLAPS_WITH]->(m)
          ON CREATE SET o.relation = f.relation, o.rationale = f.rationale,
            o.confidence = f.confidence, o.retrieval_score = f.score, o.method = 'llm',
            o.provider = $provider, o.model = $model, o.run_id = $run_id,
            o.status = 'proposed', o.recorded_at = $now, o.reviewed_by = null
        """,
        found=found,
        provider=run.provider,
        model=run.model,
        run_id=run.run_id,
        now=now,
        database_=database,
    )
    counts: dict[str, int] = {}
    for o in outcomes:
        if o.value is not None:
            counts[o.value.relation] = counts.get(o.value.relation, 0) + 1
    return {"pairs": len(outcomes), "stored": len(found), **counts}
