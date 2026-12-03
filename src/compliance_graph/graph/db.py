"""Neo4j driver construction."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from neo4j import Driver, GraphDatabase

from compliance_graph.config import Settings, get_settings


class GraphConfigError(RuntimeError):
    """Neo4j connection settings are missing or invalid."""


def make_driver(settings: Settings | None = None) -> Driver:
    settings = settings or get_settings()
    if not settings.neo4j_password:
        raise GraphConfigError("CGRAPH_NEO4J_PASSWORD is not set. Copy .env.example to .env.")
    return GraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_user, settings.neo4j_password),
        # Query notifications (e.g. "property does not exist yet") are not errors; they would
        # only clutter CLI and tool output.
        notifications_min_severity="OFF",
    )


@contextmanager
def open_driver(settings: Settings | None = None) -> Iterator[Driver]:
    driver = make_driver(settings)
    try:
        driver.verify_connectivity()
        yield driver
    finally:
        driver.close()
