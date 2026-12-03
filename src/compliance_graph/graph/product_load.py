"""Load a product's technical file into Neo4j (MERGE-based, parameterised, idempotent)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from neo4j import Driver

from compliance_graph.product.documents import ProductDocument


def load_technical_file(driver: Driver, database: str, docs: list[ProductDocument]) -> dict:
    now = datetime.now(UTC).isoformat()
    rows = [
        {
            "id": d.id,
            "props": {
                "doc_key": d.doc_key,
                "title": d.title,
                "doc_type": d.doc_type,
                "version": d.version,
                "valid_from": d.valid_from.isoformat(),
                "valid_to": d.valid_to.isoformat() if d.valid_to else None,
                "change_note": d.change_note,
                "source_path": d.source_path,
                "sha256": d.sha256,
                "synthetic": d.synthetic,
                **{f"import_{k}": v for k, v in d.provenance.items()},
            },
            "sections": [
                {
                    "id": s.id,
                    "order": i,
                    "props": {
                        "label": s.label,
                        "number": s.number,
                        "heading": s.heading,
                        "text": s.text,
                        "text_sha256": s.text_sha256,
                        "doc_key": d.doc_key,
                        "version": d.version,
                        "source_location": s.source_location,
                    },
                }
                for i, s in enumerate(d.sections)
            ],
        }
        for d in docs
    ]
    supersedes = [{"new": d.id, "old": f"{d.doc_key}@{d.supersedes}"} for d in docs if d.supersedes]
    with driver.session(database=database) as session:
        session.execute_write(
            _write, docs[0].product, all(d.synthetic for d in docs), rows, supersedes, now
        )
    return {"documents": len(rows), "sections": sum(len(r["sections"]) for r in rows)}


class ProductLoadError(ValueError):
    """The documents clash with another product's documents in the graph."""


def _write(
    tx: Any, product: str, synthetic: bool, rows: list[dict], supersedes: list[dict], now: str
) -> None:
    clashes = tx.run(
        """
        UNWIND $ids AS id
        MATCH (other:Product)-[:DOCUMENTED_BY]->(d:Document {id: id})
        WHERE other.name <> $product
        RETURN d.id AS id, other.name AS product
        """,
        ids=[r["id"] for r in rows],
        product=product,
    ).data()
    if clashes:
        # Document and section ids are <doc_key>@<version>; two products must not share them.
        found = ", ".join(f"{c['id']} ({c['product']})" for c in clashes)
        raise ProductLoadError(f"Document ids already used by another product: {found}")
    tx.run(
        """
        MERGE (p:Product {name: $product})
          ON CREATE SET p.recorded_at = $now
        SET p.synthetic = $synthetic
        WITH p
        UNWIND $rows AS row
        MERGE (d:Document {id: row.id})
          ON CREATE SET d.recorded_at = $now
        SET d += row.props
        MERGE (p)-[:DOCUMENTED_BY]->(d)
        WITH d, row
        UNWIND row.sections AS s
        MERGE (sec:Section {id: s.id})
          ON CREATE SET sec.recorded_at = $now
        SET sec += s.props
        MERGE (d)-[r:HAS_SECTION]->(sec)
        SET r.order = s.order
        """,
        product=product,
        synthetic=synthetic,
        rows=rows,
        now=now,
    ).consume()
    tx.run(
        """
        UNWIND $pairs AS pair
        MATCH (new:Document {id: pair.new}), (old:Document {id: pair.old})
        MERGE (new)-[:SUPERSEDES]->(old)
        """,
        pairs=supersedes,
    ).consume()


def load_artifacts(driver: Driver, database: str, product: str, artifacts: list) -> dict:
    """Model/dataset versions (product/artifacts.py) with SUPERSEDES, EVALUATED_ON and the
    sections that DESCRIBES them. The registry file is the source for DESCRIBES: links of this
    product's artifacts that the file no longer lists are removed, so the graph matches it."""
    now = datetime.now(UTC).isoformat()
    rows = [
        {
            "id": a.id,
            "props": {
                "ref": a.ref,
                "product": product,
                "kind": a.kind,
                "key": a.key,
                "name": a.name,
                "version": a.version,
                "valid_from": a.valid_from.isoformat(),
                "valid_to": a.valid_to.isoformat() if a.valid_to else None,
                "change_note": a.change_note,
                "sha256": a.sha256,
            },
            "supersedes": f"{product}/{a.supersedes}" if a.supersedes else None,
            "evaluated_on": [f"{product}/{ref}" for ref in a.evaluated_on],
            "described_by": [{"section": s, "note": n} for s, n in a.described_by.items()],
        }
        for a in artifacts
    ]

    def write(tx: Any) -> None:
        tx.run(
            """
            MATCH (p:Product {name: $product})
            UNWIND $rows AS row
            MERGE (a:Artifact {id: row.id})
              ON CREATE SET a.recorded_at = $now
            SET a += row.props
            MERGE (p)-[:USES]->(a)
            """,
            product=product,
            rows=rows,
            now=now,
        ).consume()
        tx.run(
            """
            UNWIND $rows AS row
            MATCH (a:Artifact {id: row.id})
            OPTIONAL MATCH (a)<-[old:DESCRIBES]-(:Section)
            DELETE old
            WITH DISTINCT a, row
            CALL (a, row) {
              WITH a, row WHERE row.supersedes IS NOT NULL
              MATCH (prev:Artifact {id: row.supersedes})
              MERGE (a)-[:SUPERSEDES]->(prev)
            }
            CALL (a, row) {
              UNWIND row.evaluated_on AS ds
              MATCH (d:Artifact {id: ds})
              MERGE (a)-[:EVALUATED_ON]->(d)
            }
            CALL (a, row) {
              UNWIND row.described_by AS link
              MATCH (s:Section {id: link.section})
              MERGE (s)-[r:DESCRIBES]->(a)
              SET r.note = link.note, r.recorded_at = $now
            }
            """,
            rows=rows,
            now=now,
        ).consume()

    with driver.session(database=database) as session:
        session.execute_write(write)
    return {
        "artifacts": len(rows),
        "described_sections": sum(len(r["described_by"]) for r in rows),
    }
