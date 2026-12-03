"""`cgraph` command-line interface."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from compliance_graph.cli_agent import agent_app
from compliance_graph.cli_law import law_app
from compliance_graph.cli_product import product_app

app = typer.Typer(
    help="MedAI Compliance Graph (research prototype, not legal or regulatory advice).",
    no_args_is_help=True,
)


app.add_typer(product_app, name="product")
app.add_typer(law_app, name="law")
app.add_typer(agent_app, name="agent")


@app.command("ui")
def ui_cmd(
    port: int = typer.Option(8501, help="Port to serve on"),
    headless: bool = typer.Option(True, help="Do not open a browser"),
    address: str = typer.Option("localhost", help="Interface to bind (localhost only by default)"),
) -> None:
    """Start the Streamlit UI (needs `uv sync --extra ui --extra embeddings`)."""
    import subprocess
    import sys
    from pathlib import Path

    app_path = Path(__file__).parent / "ui" / "app.py"
    cmd = [sys.executable, "-m", "streamlit", "run", str(app_path), "--server.port", str(port)]
    cmd += ["--server.address", address, "--server.headless", str(headless).lower()]
    # Light theme: the graph diagrams use dark text on light node colours.
    cmd += ["--browser.gatherUsageStats", "false", "--theme.base", "light"]
    cmd += ["--client.toolbarMode", "minimal"]
    raise typer.Exit(subprocess.call(cmd))


@app.command("mcp")
def mcp_cmd() -> None:
    """Serve the read-only graph tools over MCP (stdio) for any MCP client."""
    import anyio

    from compliance_graph.config import get_settings
    from compliance_graph.graph.db import make_driver
    from compliance_graph.mcp_server import serve_stdio

    settings = get_settings()
    driver = make_driver(settings)
    try:
        anyio.run(serve_stdio, driver, settings.neo4j_database)
    finally:
        driver.close()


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
        str | None, typer.Option(help="anthropic, openai or ollama (default: CGRAPH_PROVIDER)")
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
    answers: Annotated[
        Path | None,
        typer.Option(help="Replay answers from this JSON file instead of calling a provider"),
    ] = None,
    answers_source: Annotated[
        str, typer.Option(help="Provider name recorded for replayed answers")
    ] = "claude-code-agent",
    answers_model: Annotated[
        str | None, typer.Option(help="Model that produced the replayed answers")
    ] = None,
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
    if answers is not None:
        from compliance_graph.providers.replay_provider import ReplayProvider

        if not answers_model:
            raise typer.BadParameter("--answers-model is required with --answers")
        llm = ReplayProvider.from_file(answers, name=answers_source, model=answers_model)
    else:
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


@app.command("export-prompts")
def export_prompts(
    regulation: RegulationOpt,
    out: Annotated[Path, typer.Option(help="JSONL file to write")],
) -> None:
    """Write the rendered extraction prompt of every unit (to answer them outside the CLI)."""
    import json

    from compliance_graph import ingest
    from compliance_graph.config import get_settings
    from compliance_graph.extraction.extractor import render_prompts
    from compliance_graph.extraction.units import extraction_units
    from compliance_graph.sources.registry import get_spec

    settings = get_settings()
    spec = get_spec(regulation)
    celex = ingest.latest_processed(spec, settings.processed_dir)
    if celex is None:
        raise typer.BadParameter(f"Run `cgraph ingest -r {regulation}` first.")
    units = extraction_units(ingest.load_processed(settings.processed_dir, celex), spec)
    with out.open("w", encoding="utf-8") as fh:
        for unit in units:
            system, user = render_prompts(unit, spec)
            row = {"path": unit.path, "unit_uid": unit.uid, "system": system, "user": user}
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    typer.echo(f"Wrote {len(units)} prompts to {out}")


@app.command("check-answers")
def check_answers(
    regulation: RegulationOpt,
    answers: Annotated[list[Path], typer.Option(help="Answers JSON file(s) to check")],
    out: Annotated[Path, typer.Option(help="Write retry feedback per failing unit here")],
) -> None:
    """Run the pipeline's validation on replay answers; write the retry feedback it would send.

    Only the latest attempt of each unit is checked (a list of attempts ends with the newest).
    """
    import json

    from pydantic import ValidationError

    from compliance_graph import ingest, prompts
    from compliance_graph.config import get_settings
    from compliance_graph.extraction.quotes import quote_problems
    from compliance_graph.extraction.schema import ExtractionResult
    from compliance_graph.extraction.units import extraction_units
    from compliance_graph.llm import format_validation_error
    from compliance_graph.sources.registry import get_spec

    settings = get_settings()
    spec = get_spec(regulation)
    celex = ingest.latest_processed(spec, settings.processed_dir)
    units = {
        u.path: u
        for u in extraction_units(ingest.load_processed(settings.processed_dir, celex), spec)
    }
    merged: dict = {}
    for path in answers:
        merged.update(json.loads(path.read_text(encoding="utf-8")))
    missing = sorted(set(units) - set(merged))
    unknown = sorted(set(merged) - set(units))
    feedback: dict[str, str] = {}
    for unit_path, value in merged.items():
        if unit_path not in units:
            continue
        latest = value[-1] if isinstance(value, list) else value
        raw = latest if isinstance(latest, str) else json.dumps(latest, ensure_ascii=False)
        try:
            result = ExtractionResult.model_validate_json(raw)
        except ValidationError as exc:
            errors = format_validation_error(exc)
        else:
            unit = units[unit_path]
            problems = quote_problems(result, unit.text, unit.uid)
            errors = "\n".join(f"- {p}" for p in problems)
        if errors:
            feedback[unit_path] = prompts.render("retry_feedback", errors=errors)
    out.write_text(json.dumps(feedback, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    typer.echo(
        f"{len(merged)} answers, {len(feedback)} failing, {len(missing)} missing, "
        f"{len(unknown)} unknown paths -> {out}"
    )
    for name, items in (("missing", missing), ("unknown", unknown)):
        for item in items:
            typer.echo(f"  {name}: {item}")


def _embedder(settings):
    from compliance_graph.evaluation.embeddings import E5Embedder

    return E5Embedder(settings.embedding_model, cache_dir=settings.data_dir.parent / "models")


@app.command("calibrate-matcher")
def calibrate_matcher() -> None:
    """Choose the semantic matching threshold on hand-labelled statement pairs."""
    from compliance_graph.config import get_settings
    from compliance_graph.evaluation.matching import calibrate, load_pairs, save_calibration

    settings = get_settings()
    gold_dir = settings.evals_dir / "gold"
    calibration = calibrate(load_pairs(gold_dir), _embedder(settings))
    path = save_calibration(calibration, gold_dir)
    typer.echo(
        f"τ = {calibration.threshold:.3f} (F1 {calibration.f1:.2f}, P {calibration.precision:.2f},"
        f" R {calibration.recall:.2f}); lowest positive {calibration.min_positive_score:.3f}, "
        f"highest negative {calibration.max_negative_score:.3f} -> {path.name}"
    )


@app.command("eval-extraction")
def eval_extraction(
    record: Annotated[
        list[Path] | None,
        typer.Option(help="Extraction run file(s); default: newest per regulation"),
    ] = None,
) -> None:
    """Score extracted requirements against the gold set; writes a markdown report."""
    import json
    from datetime import UTC, datetime

    from compliance_graph import ingest
    from compliance_graph.config import get_settings
    from compliance_graph.evaluation.gold import load_gold_set
    from compliance_graph.evaluation.matching import load_calibration
    from compliance_graph.evaluation.metrics import evaluate_provision, totals
    from compliance_graph.evaluation.report import render_report
    from compliance_graph.extraction.extractor import git_rev, load_record

    settings = get_settings()
    gold_dir = settings.evals_dir / "gold"
    gold = load_gold_set(gold_dir)
    calibration = load_calibration(gold_dir)
    if calibration.embedding_model != settings.embedding_model:
        raise typer.BadParameter("Threshold was calibrated for another embedding model.")

    extractions = settings.data_dir / "extractions"
    paths = record or []
    if not paths:
        for key in sorted({g.regulation for g in gold.provisions}):
            candidates = sorted(extractions.glob(f"*-{key}-*.json"))
            if not candidates:
                raise typer.BadParameter(f"No extraction run for {key}; run `cgraph extract`.")
            paths.append(candidates[-1])
    records = {r.regulation_key: r for r in (load_record(p) for p in paths)}

    embedder = _embedder(settings)
    results = []
    for g in gold.provisions:
        run = records.get(g.regulation)
        if run is None:
            raise typer.BadParameter(f"No extraction run given for {g.regulation}")
        version = ingest.load_processed(settings.processed_dir, run.celex)
        results.append(evaluate_provision(g, version, run, embedder, calibration.threshold))

    report = render_report(results, list(records.values()), gold, calibration, git_rev())
    models = "+".join(sorted({r.model for r in records.values()}))
    stamp = datetime.now(UTC).strftime("%Y-%m-%d_%H%M")
    out_dir = settings.evals_dir / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    base = out_dir / f"{stamp}_extraction_{models.replace('/', '_').replace(':', '_')}"
    base.with_suffix(".md").write_text(report, encoding="utf-8")
    base.with_suffix(".json").write_text(
        json.dumps([r.model_dump() for r in results], ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    t = totals(results)
    typer.echo(
        f"P {t.precision:.2f}  R {t.recall:.2f}  F1 {t.f1:.2f}  "
        f"actor {t.actor_accuracy}  modality {t.modality_accuracy}  -> {base.name}.md"
    )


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
