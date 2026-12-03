"""Read queries behind the UI. Fixed, parameterised Cypher in read transactions only; the one
write path of the UI (link review) goes through review.links.decide_link."""

from __future__ import annotations

from typing import Any

from neo4j import Driver

from compliance_graph.tools.guard import run_fixed_query

_COUNTS = {
    "Regulation versions": "MATCH (n:RegulationVersion) RETURN count(n) AS n",
    "Provisions": "MATCH (n:Provision) RETURN count(n) AS n",
    "Requirements": (
        "MATCH (n:Requirement) WHERE n.review_status IN ['proposed', 'accepted'] "
        "RETURN count(n) AS n"
    ),
    "Document versions": "MATCH (n:Document) RETURN count(n) AS n",
    "Sections": "MATCH (n:Section) RETURN count(n) AS n",
    "Evidence links": (
        "MATCH ()-[e:EVIDENCES]->() WHERE e.copied_from IS NULL RETURN count(e) AS n"
    ),
    "AI Act ↔ MDR overlaps": "MATCH ()-[o:OVERLAPS_WITH]->() RETURN count(o) AS n",
    "Model / dataset versions": "MATCH (n:Artifact) RETURN count(n) AS n",
    "Review events": "MATCH (n:ReviewEvent) RETURN count(n) AS n",
}


def graph_counts(driver: Driver, db: str) -> dict[str, int]:
    return {label: run_fixed_query(driver, db, q)[0]["n"] for label, q in _COUNTS.items()}


def review_counts(driver: Driver, db: str) -> dict[str, int]:
    rows = run_fixed_query(
        driver,
        db,
        """
        MATCH (r:Requirement) RETURN 'requirements: ' + r.review_status AS k, count(*) AS n
        UNION ALL
        MATCH ()-[e:EVIDENCES]->() WHERE e.copied_from IS NULL
        RETURN 'evidence links: ' + e.status AS k, count(*) AS n
        UNION ALL
        MATCH ()-[o:OVERLAPS_WITH]->() RETURN 'overlaps: ' + o.status AS k, count(*) AS n
        UNION ALL
        MATCH ()-[c:CONTRADICTS]->() RETURN 'contradictions: ' + c.status AS k, count(*) AS n
        """,
    )
    return {row["k"]: row["n"] for row in rows}


def regulation_versions(driver: Driver, db: str) -> list[dict[str, Any]]:
    return run_fixed_query(
        driver,
        db,
        """
        MATCH (r:Regulation)-[:HAS_VERSION]->(v:RegulationVersion)
        RETURN r.short_name AS regulation, v.celex AS celex, v.kind AS kind,
               v.valid_from AS valid_from, v.valid_to AS valid_to, v.source_url AS source_url,
               v.retrieved_at AS retrieved_at
        ORDER BY regulation, valid_from
        """,
    )


def assessments(driver: Driver, db: str) -> list[dict[str, Any]]:
    return run_fixed_query(
        driver,
        db,
        """
        MATCH (a:Assessment)-[:ABOUT]->(p:Product)
        RETURN a.id AS id, p.name AS product, a.question AS question,
               a.assumptions AS assumptions, a.conclusion AS conclusion
        ORDER BY a.id
        """,
    )


def requirement_neighbourhood(driver: Driver, db: str, uid: str) -> dict[str, Any] | None:
    """A requirement with everything one or two hops away that the UI shows."""
    rows = run_fixed_query(
        driver,
        db,
        """
        MATCH (unit:Provision)-[:STATES]->(r:Requirement {uid: $uid})-[:QUOTES]->(q:Provision)
        MATCH (v:RegulationVersion {celex: q.celex})
        RETURN r.uid AS id, r.statement AS statement, r.actor AS actor,
               r.modality AS modality, r.review_status AS review_status,
               r.source_quote AS source_quote, r.extraction_method AS method,
               unit.regulation AS regulation, q.uid AS provision_id, q.path AS provision,
               q.full_text AS provision_text, v.celex AS text_version, v.kind AS version_kind,
               v.source_url AS source_url, v.retrieved_at AS retrieved_at,
               [(r)-[:EXTRACTED_IN]->(run:ExtractionRun)
                | run.provider + ':' + run.model][0] AS produced_by,
               [(r)-[:ACTOR_BASIS]->(b:Provision) | b.path][0] AS actor_basis,
               [(d:Document)-[:HAS_SECTION]->(s:Section)-[e:EVIDENCES]->(r)
                WHERE coalesce(e.status, 'proposed') <> 'rejected'
                | {id: s.id, label: s.label, heading: s.heading, strength: e.strength,
                   status: e.status, quote: e.quote, rationale: e.rationale,
                   current: d.valid_to IS NULL, copied: e.copied_from IS NOT NULL,
                   artifacts: [(s)-[:DESCRIBES]->(art:Artifact)
                               | {id: art.id, label: art.kind + ' ' + art.key + ' v'
                                    + art.version,
                                  replaced_by: [(nx:Artifact)-[:SUPERSEDES]->(art)
                                                | 'v' + nx.version + ' (' + nx.valid_from
                                                  + ')'][0]}],
                   contradicts: [(s)-[c:CONTRADICTS]-(o:Section)
                                 WHERE coalesce(c.status, 'proposed') <> 'rejected'
                                 | {id: o.id, label: o.label}]}] AS evidence,
               [(r)-[o:OVERLAPS_WITH]-(m:Requirement)-[:QUOTES]->(mq:Provision)
                WHERE coalesce(o.status, 'proposed') <> 'rejected'
                | {id: m.uid, provision: mq.regulation + ' ' + mq.path,
                   statement: m.statement, relation: o.relation}] AS overlaps
        """,
        uid=uid,
    )
    return rows[0] if rows else None


def artifacts(driver: Driver, db: str) -> list[dict[str, Any]]:
    return run_fixed_query(
        driver,
        db,
        """
        MATCH (p:Product)-[:USES]->(a:Artifact)
        OPTIONAL MATCH (next:Artifact)-[:SUPERSEDES]->(a)
        RETURN p.name AS product, a.kind AS kind, a.name AS name, a.version AS version,
               a.valid_from AS released, next.valid_from AS replaced_on,
               a.change_note AS change_note,
               size([(s:Section)-[:DESCRIBES]->(a) | s]) AS described_by_sections
        ORDER BY product, kind, name, released
        """,
    )
