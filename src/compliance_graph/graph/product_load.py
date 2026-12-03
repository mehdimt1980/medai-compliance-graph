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
                "synthetic": True,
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
                    },
                }
                for i, s in enumerate(d.sections)
            ],
        }
        for d in docs
    ]
    supersedes = [{"new": d.id, "old": f"{d.doc_key}@{d.supersedes}"} for d in docs if d.supersedes]
    with driver.session(database=database) as session:
        session.execute_write(_write, docs[0].product, rows, supersedes, now)
    return {"documents": len(rows), "sections": sum(len(r["sections"]) for r in rows)}


def _write(tx: Any, product: str, rows: list[dict], supersedes: list[dict], now: str) -> None:
    tx.run(
        """
        MERGE (p:Product {name: $product})
          ON CREATE SET p.recorded_at = $now, p.synthetic = true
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
