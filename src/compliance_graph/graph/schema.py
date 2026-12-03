"""Constraints and indexes. Every statement uses IF NOT EXISTS, so applying twice is a no-op."""

from __future__ import annotations

from neo4j import Driver

# (label, property) pairs that identify a node.
UNIQUE_KEYS: tuple[tuple[str, str], ...] = (
    ("Regulation", "celex_base"),
    ("RegulationVersion", "celex"),
    ("Provision", "uid"),
    ("Requirement", "uid"),
    ("ExtractionRun", "run_id"),
    ("ReviewEvent", "id"),
    ("Standard", "number"),
    ("Guidance", "id"),
    ("Product", "name"),
    ("Document", "id"),
    ("Section", "id"),
    ("Assessment", "id"),
    ("JudgingRun", "run_id"),
)

# Lookup indexes for common filters (citations, review queue, actor/modality queries).
PROPERTY_INDEXES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("provision_celex_canonical", "Provision", ("celex", "canonical_id")),
    ("provision_path", "Provision", ("path",)),
    ("requirement_review_status", "Requirement", ("review_status",)),
    ("requirement_actor_modality", "Requirement", ("actor", "modality")),
    ("document_doc_key", "Document", ("doc_key", "version")),
)

FULLTEXT_INDEXES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("provision_text", "Provision", ("text", "heading")),
    ("requirement_statement", "Requirement", ("statement", "source_quote")),
    ("section_text", "Section", ("heading", "text")),
)

# (index name, label) of the embedding vector indexes; property is always `embedding`.
VECTOR_INDEXES: tuple[tuple[str, str], ...] = (
    ("requirement_embedding", "Requirement"),
    ("section_embedding", "Section"),
)


def schema_statements(embedding_dim: int) -> list[str]:
    """All DDL statements. Names and labels are constants from this module, never user input."""
    if not isinstance(embedding_dim, int) or not 1 <= embedding_dim <= 4096:
        raise ValueError(f"Invalid embedding dimension: {embedding_dim!r}")
    statements = [
        f"CREATE CONSTRAINT {label.lower()}_{prop}_unique IF NOT EXISTS "
        f"FOR (n:{label}) REQUIRE n.{prop} IS UNIQUE"
        for label, prop in UNIQUE_KEYS
    ]
    statements += [
        f"CREATE INDEX {name} IF NOT EXISTS FOR (n:{label}) "
        f"ON ({', '.join(f'n.{p}' for p in props)})"
        for name, label, props in PROPERTY_INDEXES
    ]
    statements += [
        f"CREATE FULLTEXT INDEX {name} IF NOT EXISTS FOR (n:{label}) "
        f"ON EACH [{', '.join(f'n.{p}' for p in props)}]"
        for name, label, props in FULLTEXT_INDEXES
    ]
    statements += [
        f"CREATE VECTOR INDEX {name} IF NOT EXISTS "
        f"FOR (n:{label}) ON (n.embedding) OPTIONS {{indexConfig: {{"
        f"`vector.dimensions`: {embedding_dim}, `vector.similarity_function`: 'cosine'"
        "}}"
        for name, label in VECTOR_INDEXES
    ]
    return statements


def apply_schema(driver: Driver, database: str, embedding_dim: int) -> list[str]:
    statements = schema_statements(embedding_dim)
    with driver.session(database=database) as session:
        for statement in statements:
            session.run(statement).consume()
        session.run("CALL db.awaitIndexes(300)").consume()
    return statements


def describe_schema(driver: Driver, database: str) -> dict[str, list[str]]:
    with driver.session(database=database) as session:
        constraints = [r["name"] for r in session.run("SHOW CONSTRAINTS YIELD name")]
        indexes = [
            f"{r['name']} ({r['type']})"
            for r in session.run("SHOW INDEXES YIELD name, type WHERE type <> 'LOOKUP'")
        ]
    return {"constraints": sorted(constraints), "indexes": sorted(indexes)}
