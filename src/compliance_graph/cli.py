"""`cgraph` command-line interface."""

from __future__ import annotations

from typing import Annotated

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


RegulationOpt = Annotated[str, typer.Option("--regulation", "-r", help="ai_act or mdr")]
CelexOpt = Annotated[
    str | None, typer.Option(help="Specific CELEX (default: latest consolidated version)")
]


@app.command()
def fetch(regulation: RegulationOpt, celex: CelexOpt = None) -> None:
    """Download a regulation (XHTML + provenance metadata) from Cellar into data/raw/."""
    from compliance_graph import ingest
    from compliance_graph.config import get_settings
    from compliance_graph.sources.registry import get_spec

    meta = ingest.fetch(get_spec(regulation), get_settings().raw_dir, celex)
    typer.echo(f"Downloaded {meta.celex} ({meta.sha256[:12]}) from {meta.cellar_url}")
    typer.echo(f"{len(meta.amending_acts)} amending/correcting acts recorded.")


@app.command("ingest")
def ingest_cmd(
    regulation: RegulationOpt,
    celex: CelexOpt = None,
    graph: Annotated[bool, typer.Option(help="Also load into Neo4j")] = True,
    offline: Annotated[
        bool, typer.Option(help="Rebuild the graph from data/processed/ without parsing")
    ] = False,
) -> None:
    """Parse a downloaded regulation into data/processed/ and load it into Neo4j."""
    from compliance_graph import ingest
    from compliance_graph.config import get_settings
    from compliance_graph.parsing.consolidated import ParseError
    from compliance_graph.sources.registry import get_spec

    settings = get_settings()
    spec = get_spec(regulation)
    if offline:
        celex = celex or ingest.latest_processed(spec, settings.processed_dir)
        if celex is None:
            raise typer.BadParameter(f"No processed JSON for {regulation} in data/processed/")
        parsed = ingest.load_processed(settings.processed_dir, celex)
    else:
        celex = celex or ingest.latest_downloaded(spec, settings.raw_dir)
        if celex is None:
            celex = ingest.fetch(spec, settings.raw_dir).celex
            typer.echo(f"Fetched {celex}")
        try:
            parsed = ingest.parse_and_store(spec, settings.raw_dir, settings.processed_dir, celex)
        except ParseError as exc:
            typer.echo(f"Parse failed: {exc}", err=True)
            for issue in exc.issues:
                typer.echo(f"  - {issue}", err=True)
            raise typer.Exit(1) from exc
        count = sum(1 for _ in parsed.walk())
        typer.echo(f"Parsed {celex}: {count} provisions -> data/processed/{celex}.json")

    if graph:
        from compliance_graph.graph.db import open_driver
        from compliance_graph.graph.load import load_regulation_version

        with open_driver(settings) as driver:
            stats = load_regulation_version(driver, settings.neo4j_database, parsed)
        typer.echo(f"Loaded into Neo4j: {stats}")


if __name__ == "__main__":
    app()
