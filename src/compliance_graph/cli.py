"""`cgraph` command-line interface."""

from __future__ import annotations

import typer

app = typer.Typer(
    help="MedAI Compliance Graph (research prototype, not legal or regulatory advice).",
    no_args_is_help=True,
)


@app.callback()
def main() -> None:
    """Keep `cgraph` a command group even while it has a single command."""


@app.command()
def version() -> None:
    """Print the package version."""
    from compliance_graph import __version__

    typer.echo(__version__)


@app.command()
def schema() -> None:
    """Create constraints, indexes and the vector index in Neo4j (safe to run repeatedly)."""
    from compliance_graph.config import get_settings
    from compliance_graph.graph.db import open_driver
    from compliance_graph.graph.schema import apply_schema, describe_schema

    settings = get_settings()
    with open_driver(settings) as driver:
        statements = apply_schema(driver, settings.neo4j_database, settings.embedding_dim)
        state = describe_schema(driver, settings.neo4j_database)
    typer.echo(f"Applied {len(statements)} idempotent schema statements.")
    typer.echo(f"Constraints ({len(state['constraints'])}): {', '.join(state['constraints'])}")
    typer.echo(f"Indexes ({len(state['indexes'])}): {', '.join(state['indexes'])}")


if __name__ == "__main__":
    app()
