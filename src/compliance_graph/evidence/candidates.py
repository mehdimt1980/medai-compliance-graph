"""Embeddings in Neo4j and candidate retrieval through its vector indexes.

Requirements are embedded as e5 *queries* and sections as e5 *passages* (asymmetric
retrieval); both are stored on the nodes and searched with ``db.index.vector.queryNodes``.
Retrieval only proposes candidates: every link is judged afterwards.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from neo4j import Driver

from compliance_graph.evaluation.embeddings import Embedder

SECTION_INDEX = "section_embedding"


@dataclass(frozen=True)
class CandidateSection:
    id: str
    label: str
    heading: str
    text: str
    score: float


@dataclass
class RequirementCandidates:
    uid: str
    regulation: str
    quoted_path: str
    statement: str
    actor: str
    modality: str
    source_quote: str
    sections: list[CandidateSection] = field(default_factory=list)


@dataclass(frozen=True)
class SectionPair:
    a: CandidateSection
    b: CandidateSection
    score: float

    @property
    def key(self) -> str:
        return f"{self.a.id}|{self.b.id}"


def _in_scope_requirements_query() -> str:
    return """
    MATCH (:Assessment {id: $assessment})-[:IN_SCOPE]->(unit:Provision)-[:STATES]->(r:Requirement)
    WHERE r.review_status IN ['proposed', 'accepted']
    MATCH (r)-[:QUOTES]->(q:Provision)
    """


def embed_scope(driver: Driver, database: str, assessment: str, embedder: Embedder) -> dict:
    """Embed in-scope requirements and all product sections that lack a current embedding."""
    model = embedder.name
    reqs, _, _ = driver.execute_query(
        _in_scope_requirements_query()
        + "WHERE r.embedding_model IS NULL OR r.embedding_model <> $model "
        "RETURN DISTINCT r.uid AS uid, r.statement AS text",
        assessment=assessment,
        model=model,
        database_=database,
    )
    secs, _, _ = driver.execute_query(
        """
        MATCH (:Product)-[:DOCUMENTED_BY]->(:Document)-[:HAS_SECTION]->(s:Section)
        WHERE s.embedding_model IS NULL OR s.embedding_model <> $model
           OR s.embedded_sha <> s.text_sha256
        RETURN s.id AS id, s.heading + '. ' + s.text AS text, s.text_sha256 AS sha
        """,
        model=model,
        database_=database,
    )
    if reqs:
        vectors = embedder.embed([r["text"] for r in reqs], prefix="query: ")
        driver.execute_query(
            """
            UNWIND $rows AS row
            MATCH (r:Requirement {uid: row.uid})
            CALL db.create.setNodeVectorProperty(r, 'embedding', row.vector)
            SET r.embedding_model = $model
            """,
            rows=[{"uid": r["uid"], "vector": v} for r, v in zip(reqs, vectors, strict=True)],
            model=model,
            database_=database,
        )
    if secs:
        vectors = embedder.embed([s["text"] for s in secs], prefix="passage: ")
        driver.execute_query(
            """
            UNWIND $rows AS row
            MATCH (s:Section {id: row.id})
            CALL db.create.setNodeVectorProperty(s, 'embedding', row.vector)
            SET s.embedding_model = $model, s.embedded_sha = row.sha
            """,
            rows=[
                {"id": s["id"], "vector": v, "sha": s["sha"]}
                for s, v in zip(secs, vectors, strict=True)
            ],
            model=model,
            database_=database,
        )
    return {"requirements": len(reqs), "sections": len(secs)}


def evidence_candidates(
    driver: Driver, database: str, assessment: str, k: int
) -> list[RequirementCandidates]:
    """Top-k sections (all document versions) for every in-scope requirement."""
    records, _, _ = driver.execute_query(
        _in_scope_requirements_query()
        + """
        CALL db.index.vector.queryNodes($index, $k, r.embedding) YIELD node, score
        WITH r, q, unit, node, score ORDER BY score DESC
        WITH r, q, unit, collect({id: node.id, label: node.label, heading: node.heading,
                                  text: node.text, score: score}) AS sections
        RETURN r.uid AS uid, unit.regulation AS regulation, q.path AS quoted_path,
               r.statement AS statement, r.actor AS actor, r.modality AS modality,
               r.source_quote AS source_quote, sections
        ORDER BY regulation, unit.uid, r.quote_start
        """,
        assessment=assessment,
        index=SECTION_INDEX,
        k=k,
        database_=database,
    )
    out = []
    for rec in records:
        data = dict(rec)
        sections = [CandidateSection(**s) for s in data.pop("sections")]
        out.append(RequirementCandidates(**data, sections=sections))
    return out


def contradiction_candidates(
    driver: Driver, database: str, per_section: int, min_score: float
) -> list[SectionPair]:
    """Pairs of similar sections from different current documents (each pair once)."""
    records, _, _ = driver.execute_query(
        """
        MATCH (d:Document)-[:HAS_SECTION]->(s:Section) WHERE d.valid_to IS NULL
        CALL db.index.vector.queryNodes($index, $fetch, s.embedding) YIELD node, score
        MATCH (d2:Document)-[:HAS_SECTION]->(node)
        WHERE d2.valid_to IS NULL AND d2.doc_key <> d.doc_key AND score >= $min_score
        WITH s, node, score ORDER BY score DESC
        WITH s, collect({node: node, score: score})[..$per_section] AS top
        UNWIND top AS t
        WITH s, t.node AS o, t.score AS score
        RETURN s.id AS a_id, s.label AS a_label, s.heading AS a_heading, s.text AS a_text,
               o.id AS b_id, o.label AS b_label, o.heading AS b_heading, o.text AS b_text,
               score
        """,
        index=SECTION_INDEX,
        fetch=per_section * 6,
        per_section=per_section,
        min_score=min_score,
        database_=database,
    )
    pairs: dict[tuple[str, str], SectionPair] = {}
    for r in records:
        a = CandidateSection(r["a_id"], r["a_label"], r["a_heading"], r["a_text"], r["score"])
        b = CandidateSection(r["b_id"], r["b_label"], r["b_heading"], r["b_text"], r["score"])
        if b.id < a.id:
            a, b = b, a
        pairs.setdefault((a.id, b.id), SectionPair(a, b, r["score"]))
    return sorted(pairs.values(), key=lambda p: p.key)
