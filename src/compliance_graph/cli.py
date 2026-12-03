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


@app.command()
def extract(
    regulation: RegulationOpt,
    provider: Annotated[
        str | None, typer.Option(help="anthropic or ollama (default: CGRAPH_PROVIDER)")
    ] = None,
    only: Annotated[
        list[str] | None,
        typer.Option(help="Restrict to provisions by canonical id, e.g. art_9.par_2"),
    ] = None,
    gold_only: Annotated[
        bool, typer.Option(help="Restrict to the provisions in the extraction gold set")
    ] = False,
    force: Annotated[bool, typer.Option(help="Ignore cached LLM responses")] = False,
    graph: Annotated[bool, typer.Option(help="Store requirements in Neo4j")] = True,
) -> None:
    """Extract atomic requirements with an LLM (stored as review_status=proposed)."""
    from compliance_graph import ingest
    from compliance_graph.config import get_settings
    from compliance_graph.extraction.extractor import run_extraction, save_record
    from compliance_graph.providers import make_provider
    from compliance_graph.sources.registry import get_spec

    settings = get_settings()
    spec = get_spec(regulation)
    celex = ingest.latest_processed(spec, settings.processed_dir)
    if celex is None:
        raise typer.BadParameter(f"Run `cgraph ingest -r {regulation}` first.")
    version = ingest.load_processed(settings.processed_dir, celex)
    if gold_only:
        from compliance_graph.evaluation.gold import load_gold

        only = [*(only or []), *(g.canonical_id for g in load_gold(settings.evals_dir / "gold"))]
    llm = make_provider(settings, provider)

    def progress(outcome) -> None:
        status = "FAILED" if outcome.error else f"{len(outcome.requirements):>2} req"
        source = "cache" if outcome.cached else f"{outcome.attempts} call(s)"
        typer.echo(f"  {status}  {outcome.path}  [{source}]")

    typer.echo(f"Extracting from {celex} with {llm.name}:{llm.model}")
    record = run_extraction(
        version,
        spec,
        llm,
        settings.cache_dir,
        max_retries=settings.max_retries,
        force=force,
        only=only,
        on_unit=progress,
    )
    path = save_record(record, settings.data_dir / "extractions")
    typer.echo(
        f"{len(record.requirements)} requirements from {len(record.units)} units, "
        f"{len(record.failures)} failed -> {path.relative_to(settings.data_dir.parent)}"
    )
    if graph:
        from compliance_graph.graph.db import open_driver
        from compliance_graph.graph.requirements import store_extraction_run

        with open_driver(settings) as driver:
            stats = store_extraction_run(driver, settings.neo4j_database, record)
        typer.echo(f"Stored in Neo4j: {stats}")
    if record.failures:
        for failed in record.failures:
            typer.echo(f"FAILED {failed.path}: {failed.error}", err=True)
        raise typer.Exit(1)


@app.command()
def review(
    regulation: Annotated[
        str | None, typer.Option("--regulation", "-r", help="ai_act or mdr (default: all)")
    ] = None,
    reviewer: Annotated[
        str | None, typer.Option(help="Name stored on review events (default: git user.name)")
    ] = None,
    limit: Annotated[int | None, typer.Option(help="Review at most this many")] = None,
) -> None:
    """Accept, edit or reject proposed requirements one by one."""
    from rich.console import Console

    from compliance_graph.config import get_settings
    from compliance_graph.graph.db import open_driver
    from compliance_graph.review import store
    from compliance_graph.review.session import default_reviewer, run_review
    from compliance_graph.sources.registry import get_spec

    settings = get_settings()
    name = default_reviewer(reviewer or settings.reviewer)
    short_name = get_spec(regulation).short_name if regulation else None
    console = Console()

    with open_driver(settings) as driver:
        db = settings.neo4j_database
        items = store.fetch_queue(driver, db, short_name, limit)
        if not items:
            console.print("No proposed requirements to review.")
            return
        console.print(f"Reviewing {len(items)} proposed requirement(s) as {name!r}.")

        class Backend:
            def decide(self, item, decision, note):
                store.record_decision(driver, db, item.uid, decision, name, note)

            def edit(self, item, edit, note):
                return store.record_edit(driver, db, item, edit, name, note)

        def ask(question: str, default: str | None) -> str:
            return typer.prompt(question, default=default or "", show_default=bool(default))

        summary = run_review(items, Backend(), ask, console)
    console.print(
        f"accepted {summary.accepted}, edited {summary.edited}, rejected {summary.rejected}, "
        f"skipped {summary.skipped}, errors {len(summary.errors)}"
    )


if __name__ == "__main__":
    app()
