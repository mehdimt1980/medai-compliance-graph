"""Guard for model-written Cypher on the agent path.

Layers (each one alone would stop a write):
1. Static checks: one statement only, no LOAD CSV (reads files/URLs although it is a "read"),
   only allow-listed procedures, no APOC/dbms/admin procedures, no ``USE`` of other databases.
2. ``EXPLAIN`` in a read transaction: Neo4j must classify the query as read-only (``r``).
3. Execution in a read transaction (``default_access_mode=READ``): the server rejects writes.
Results are capped in rows and time.
"""

from __future__ import annotations

import re
from typing import Any

from neo4j import READ_ACCESS, Driver, unit_of_work

ALLOWED_PROCEDURES = frozenset(
    {
        "db.index.fulltext.queryNodes",
        "db.index.vector.queryNodes",
        "db.labels",
        "db.relationshipTypes",
        "db.propertyKeys",
    }
)
MAX_ROWS = 200
TIMEOUT_S = 10.0

_PROCEDURE = re.compile(r"\bCALL\s+([A-Za-z_][\w.]*)\s*\(", re.IGNORECASE)
_FORBIDDEN = [
    (re.compile(r"\bLOAD\s+CSV\b", re.IGNORECASE), "LOAD CSV is not allowed (file/URL access)"),
    (re.compile(r"\bapoc\.", re.IGNORECASE), "APOC procedures and functions are not allowed"),
    (re.compile(r"\bdbms\.", re.IGNORECASE), "dbms procedures are not allowed"),
    (
        re.compile(r"^\s*USE\b|\bUSE\s+\w+\s", re.IGNORECASE),
        "USE of other databases is not allowed",
    ),
    (
        re.compile(
            r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|GRANT|DENY|REVOKE|ALTER)\b",
            re.IGNORECASE,
        ),
        "write or admin clauses are not allowed",
    ),
]


class CypherRejectedError(ValueError):
    """The query was refused by the guard."""


def _strip_literals(query: str) -> str:
    """Remove string literals and comments so keywords inside them do not trigger checks."""
    query = re.sub(r"//[^\n]*", " ", query)
    query = re.sub(r"/\*.*?\*/", " ", query, flags=re.DOTALL)
    return re.sub(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"", "''", query)


def static_check(query: str) -> None:
    code = _strip_literals(query)
    if ";" in code.strip().rstrip(";"):
        raise CypherRejectedError("only one statement is allowed")
    for pattern, reason in _FORBIDDEN:
        if pattern.search(code):
            raise CypherRejectedError(reason)
    for name in _PROCEDURE.findall(code):
        if name not in ALLOWED_PROCEDURES:
            raise CypherRejectedError(f"procedure {name} is not allowed")


def _plain(value: Any) -> Any:
    """Neo4j values -> JSON-friendly data; embeddings are dropped."""
    if hasattr(value, "items") and hasattr(value, "element_id"):  # Node / Relationship
        props = {k: v for k, v in dict(value.items()).items() if k != "embedding"}
        labels = list(getattr(value, "labels", [])) or [getattr(value, "type", "")]
        return {"_labels": labels, **{k: _plain(v) for k, v in props.items()}}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items() if k != "embedding"}
    if hasattr(value, "iso_format"):
        return value.iso_format()
    return value


def run_read_query(
    driver: Driver, database: str, query: str, parameters: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Read-only, parameterised execution of model-written Cypher (all three layers)."""
    static_check(query)
    params = parameters or {}

    @unit_of_work(timeout=TIMEOUT_S)
    def explain(tx):
        return tx.run("EXPLAIN " + query, params).consume()

    @unit_of_work(timeout=TIMEOUT_S)
    def work(tx):
        rows = []
        for record in tx.run(query, params):
            rows.append({k: _plain(v) for k, v in record.items()})
            if len(rows) >= MAX_ROWS:
                break
        return rows

    with driver.session(database=database, default_access_mode=READ_ACCESS) as session:
        summary = session.execute_read(explain)
        if summary.query_type != "r":
            raise CypherRejectedError(
                f"Neo4j classifies the query as {summary.query_type!r}, not read"
            )
        return session.execute_read(work)


def run_fixed_query(
    driver: Driver, database: str, query: str, **parameters: Any
) -> list[dict[str, Any]]:
    """Execution path for the catalog's own (fixed, reviewed) queries: read transaction only."""

    @unit_of_work(timeout=TIMEOUT_S)
    def work(tx):
        return [{k: _plain(v) for k, v in r.items()} for r in tx.run(query, parameters)]

    with driver.session(database=database, default_access_mode=READ_ACCESS) as session:
        return session.execute_read(work)
