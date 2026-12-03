"""Write version history to Neo4j: validity intervals and provision version edges."""

from __future__ import annotations

from neo4j import Driver

from compliance_graph.graph.load import provision_uid
from compliance_graph.parsing.model import ParsedRegulationVersion
from compliance_graph.versions import VersionDiff


def link_versions(
    driver: Driver,
    database: str,
    versions: list[ParsedRegulationVersion],
    diffs: list[VersionDiff],
) -> dict[str, int]:
    """``versions`` in chronological order; ``diffs`` between consecutive versions."""
    intervals = [
        {
            "celex": v.celex,
            "valid_from": v.version_date,
            "valid_to": versions[i + 1].version_date if i + 1 < len(versions) else None,
        }
        for i, v in enumerate(versions)
    ]
    edges, added, removed = [], [], []
    for d in diffs:
        for c in d.changes:
            old_uid = provision_uid(d.old_celex, c.canonical_id)
            new_uid = provision_uid(d.new_celex, c.canonical_id)
            if c.change in {"changed", "unchanged"}:
                edges.append(
                    {
                        "old": old_uid,
                        "new": new_uid,
                        "change": c.change,
                        "own": c.own_text_changed,
                        "reasons": c.reasons,
                    }
                )
            elif c.change == "added":
                added.append({"uid": new_uid, "version": d.new_celex, "reasons": c.reasons})
            else:
                removed.append({"uid": old_uid, "version": d.new_celex, "reasons": c.reasons})
    driver.execute_query(
        """
        UNWIND $intervals AS i
        MATCH (v:RegulationVersion {celex: i.celex})
        SET v.valid_from = i.valid_from, v.valid_to = i.valid_to,
            v.validity_source = 'version dates (OJ publication / consolidation date, Cellar)'
        WITH v, i
        MATCH (v)-[:HAS_PROVISION]->(:Provision)-[:HAS_PART*0..]->(p:Provision)
        SET p.text_valid_from = i.valid_from, p.text_valid_to = i.valid_to
        """,
        intervals=intervals,
        database_=database,
    )
    driver.execute_query(
        """
        UNWIND $edges AS e
        MATCH (old:Provision {uid: e.old}), (new:Provision {uid: e.new})
        MERGE (old)-[r:NEXT_VERSION]->(new)
        SET r.change = e.change, r.own_text_changed = e.own, r.reasons = e.reasons
        """,
        edges=edges,
        database_=database,
    )
    # Two statements: in one, an empty $added would yield no rows and skip the removals.
    driver.execute_query(
        """
        UNWIND $added AS a
        MATCH (p:Provision {uid: a.uid}), (v:RegulationVersion {celex: a.version})
        MERGE (p)-[r:ADDED_IN]->(v) SET r.reasons = a.reasons
        """,
        added=added,
        database_=database,
    )
    driver.execute_query(
        """
        UNWIND $removed AS x
        MATCH (p:Provision {uid: x.uid}), (v:RegulationVersion {celex: x.version})
        MERGE (p)-[r:REMOVED_IN]->(v) SET r.reasons = x.reasons
        """,
        removed=removed,
        database_=database,
    )
    return {
        "versions": len(versions),
        "next_version_edges": len(edges),
        "added": len(added),
        "removed": len(removed),
    }
