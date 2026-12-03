"""Load a parsed regulation version into Neo4j. All writes are MERGE-based and parameterised."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from neo4j import Driver

from compliance_graph.parsing.model import ParsedProvision, ParsedRegulationVersion


def provision_uid(celex: str, canonical_id: str) -> str:
    return f"{celex}/{canonical_id}"


def _flatten(
    version: ParsedRegulationVersion,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    def visit(p: ParsedProvision, parent_uid: str | None, order: int) -> None:
        uid = provision_uid(version.celex, p.canonical_id)
        nodes.append(
            {
                "uid": uid,
                "props": {
                    "celex": version.celex,
                    "regulation": version.short_name,
                    "canonical_id": p.canonical_id,
                    "path": p.path,
                    "kind": p.kind,
                    "label": p.label,
                    "heading": p.heading,
                    "text": p.text,
                    "full_text": p.full_text,
                    "text_sha256": p.text_sha256,
                    "amendment_markers": [m.as_str() for m in p.amendment_markers],
                    "partial": p.partial,
                    "division": p.division,
                    # Legal validity is not derived in Phase 1 (see CLAUDE.md, no legal facts
                    # from memory); it will come from ingested application provisions.
                    "valid_from": None,
                    "valid_to": None,
                    "validity_status": "unverified",
                },
            }
        )
        if parent_uid is not None:
            edges.append({"parent": parent_uid, "child": uid, "order": order})
        for i, child in enumerate(p.children):
            visit(child, uid, i)

    for i, top in enumerate(version.provisions):
        visit(top, None, i)
    return nodes, edges


def load_regulation_version(
    driver: Driver, database: str, version: ParsedRegulationVersion
) -> dict[str, int]:
    nodes, edges = _flatten(version)
    top_uids = [provision_uid(version.celex, p.canonical_id) for p in version.provisions]
    now = datetime.now(UTC).isoformat()

    with driver.session(database=database) as session:
        session.execute_write(_write_version, version, now)
        session.execute_write(_write_provisions, version.celex, nodes, top_uids, edges, now)
        session.execute_write(_write_amendments, version)
    return {"provisions": len(nodes), "part_edges": len(edges)}


def _write_version(tx: Any, version: ParsedRegulationVersion, now: str) -> None:
    tx.run(
        """
        MERGE (r:Regulation {celex_base: $celex_base})
          ON CREATE SET r.recorded_at = $now
        SET r.short_name = $short_name, r.title = $title, r.key = $key
        MERGE (v:RegulationVersion {celex: $celex})
          ON CREATE SET v.recorded_at = $now
        SET v.kind = $kind, v.version_date = $version_date, v.source_url = $source_url,
            v.cellar_url = $cellar_url, v.retrieved_at = $retrieved_at,
            v.raw_sha256 = $raw_sha256, v.parser_version = $parser_version,
            v.scope = $scope, v.disclaimer = $disclaimer
        MERGE (r)-[:HAS_VERSION]->(v)
        """,
        celex_base=version.celex_base,
        short_name=version.short_name,
        title=version.title,
        key=version.regulation_key,
        celex=version.celex,
        kind=version.kind,
        version_date=version.version_date,
        source_url=version.source_url,
        cellar_url=version.cellar_url,
        retrieved_at=version.retrieved_at.isoformat(),
        raw_sha256=version.raw_sha256,
        parser_version=version.parser_version,
        scope=version.scope,
        disclaimer=version.disclaimer,
        now=now,
    ).consume()


def _write_provisions(
    tx: Any,
    celex: str,
    nodes: list[dict[str, Any]],
    top_uids: list[str],
    edges: list[dict[str, Any]],
    now: str,
) -> None:
    tx.run(
        """
        UNWIND $nodes AS n
        MERGE (p:Provision {uid: n.uid})
          ON CREATE SET p.recorded_at = $now
        SET p += n.props
        """,
        nodes=nodes,
        now=now,
    ).consume()
    tx.run(
        """
        MATCH (v:RegulationVersion {celex: $celex})
        UNWIND range(0, size($top) - 1) AS i
        MATCH (p:Provision {uid: $top[i]})
        MERGE (v)-[e:HAS_PROVISION]->(p)
        SET e.order = i
        """,
        celex=celex,
        top=top_uids,
    ).consume()
    tx.run(
        """
        UNWIND $edges AS e
        MATCH (parent:Provision {uid: e.parent}), (child:Provision {uid: e.child})
        MERGE (parent)-[r:HAS_PART]->(child)
        SET r.order = e.order
        """,
        edges=edges,
    ).consume()


def _write_amendments(tx: Any, version: ParsedRegulationVersion) -> None:
    tx.run(
        """
        MATCH (v:RegulationVersion {celex: $celex})
        UNWIND $acts AS a
        MERGE (m:Regulation {celex_base: a.celex})
        SET m.title = coalesce(a.title, m.title), m.date = a.date
        MERGE (v)-[r:AMENDED_BY]->(m)
        SET r.relation = a.relation, r.source = 'cellar-sparql'
        """,
        celex=version.celex,
        acts=version.amending_acts,
    ).consume()
