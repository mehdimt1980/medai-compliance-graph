"""Embeddings in Neo4j and candidate retrieval through its vector indexes.

Requirements are embedded as e5 *queries* and sections as e5 *passages* (asymmetric
retrieval); both are stored on the nodes and searched with ``db.index.vector.queryNodes``.
Evidence candidates combine that with Neo4j's full-text (BM25) index. Retrieval only proposes
candidates: every link is judged afterwards.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from neo4j import Driver

from compliance_graph.evaluation.embeddings import Embedder

SECTION_INDEX = "section_embedding"
FULLTEXT_INDEX = "section_text"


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


# Words too common in requirements and technical files to help BM25 ranking.
_STOPWORD_TEXT = (
    "the and for that shall with this such from into their they them which where when "
    "have been being other than also under within those these there provider "
    "manufacturer system systems ensure"
)
_STOPWORDS = frozenset(_STOPWORD_TEXT.split())
RRF_K = 60  # reciprocal-rank-fusion constant (the common default)


def fulltext_query(*texts: str) -> str:
    """A Lucene query of plain words (OR semantics). Only [a-z0-9] terms reach the parser, so
    no user or model text can inject query syntax."""
    words = []
    for text in texts:
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            if len(word) > 3 and word not in _STOPWORDS and word not in words:
                words.append(word)
    return " ".join(words[:40])


def _fuse(ranked_lists: list[list[dict[str, Any]]], k: int) -> list[tuple[dict[str, Any], float]]:
    """Reciprocal-rank fusion; identical texts (e.g. unchanged sections of a superseded
    version) collapse onto one candidate, preferring the current document version."""
    scores: dict[str, float] = {}
    best: dict[str, dict[str, Any]] = {}
    for ranked in ranked_lists:
        for rank, row in enumerate(ranked, start=1):
            key = row["sha"]
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank)
            kept = best.get(key)
            if kept is None or (row["current"] and not kept["current"]):
                best[key] = row
    order = sorted(scores, key=lambda key: scores[key], reverse=True)[:k]
    return [(best[key], scores[key]) for key in order]


def evidence_candidates(
    driver: Driver, database: str, assessment: str, k: int, fetch: int = 30
) -> list[RequirementCandidates]:
    """Top-k sections per in-scope requirement by hybrid retrieval.

    Vector search (requirement statement vs section passages) and BM25 full-text search
    (statement + legal quote) each return ``fetch`` sections of any document version; the two
    rankings are fused with reciprocal-rank fusion and identical texts are de-duplicated.
    """
    requirements, _, _ = driver.execute_query(
        _in_scope_requirements_query()
        + """
        RETURN DISTINCT r.uid AS uid, unit.regulation AS regulation, q.path AS quoted_path,
               r.statement AS statement, r.actor AS actor, r.modality AS modality,
               r.source_quote AS source_quote, unit.uid AS unit_uid, r.quote_start AS start
        ORDER BY regulation, unit_uid, start
        """,
        assessment=assessment,
        database_=database,
        routing_="r",
    )
    # Only sections of the assessed product: another product's file is never evidence here.
    section_fields = """
        MATCH (:Assessment {id: $assessment})-[:ABOUT]->(:Product)-[:DOCUMENTED_BY]->
              (d:Document)-[:HAS_SECTION]->(node)
        RETURN node.id AS id, node.label AS label, node.heading AS heading, node.text AS text,
               node.text_sha256 AS sha, d.valid_to IS NULL AS current, score
        ORDER BY score DESC
    """
    out = []
    for req in requirements:
        vector, _, _ = driver.execute_query(
            "MATCH (r:Requirement {uid: $uid}) "
            "CALL db.index.vector.queryNodes($index, $fetch, r.embedding) YIELD node, score"
            + section_fields,
            uid=req["uid"],
            index=SECTION_INDEX,
            fetch=fetch,
            assessment=assessment,
            database_=database,
            routing_="r",
        )
        query = fulltext_query(req["statement"], req["source_quote"])
        text_hits: list = []
        if query:
            text_hits, _, _ = driver.execute_query(
                "CALL db.index.fulltext.queryNodes($index, $query, {limit: $fetch}) "
                "YIELD node, score" + section_fields,
                index=FULLTEXT_INDEX,
                query=query,
                fetch=fetch,
                assessment=assessment,
                database_=database,
                routing_="r",
            )
        fused = _fuse([[dict(r) for r in vector], [dict(r) for r in text_hits]], k)
        data = {
            key: req[key] for key in RequirementCandidates.__dataclass_fields__ if key != "sections"
        }
        data["sections"] = [
            CandidateSection(row["id"], row["label"], row["heading"], row["text"], score)
            for row, score in fused
        ]
        out.append(RequirementCandidates(**data))
    return out


def contradiction_candidates(
    driver: Driver, database: str, per_section: int, min_score: float
) -> list[SectionPair]:
    """Pairs of similar sections from different current documents of the same product (each
    pair once)."""
    records, _, _ = driver.execute_query(
        """
        MATCH (p:Product)-[:DOCUMENTED_BY]->(d:Document)-[:HAS_SECTION]->(s:Section)
        WHERE d.valid_to IS NULL
        CALL db.index.vector.queryNodes($index, $fetch, s.embedding) YIELD node, score
        MATCH (p)-[:DOCUMENTED_BY]->(d2:Document)-[:HAS_SECTION]->(node)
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
