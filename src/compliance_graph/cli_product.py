"""`cgraph product ...`: technical file, evidence linking, gap analysis (Phase 2)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import typer

product_app = typer.Typer(
    help="Technical file, evidence linking and gap analysis for the assessed product.",
    no_args_is_help=True,
)

ProviderOpt = Annotated[
    str | None, typer.Option(help="anthropic, openai or ollama (default: CGRAPH_PROVIDER)")
]
ExportOpt = Annotated[
    Path | None, typer.Option(help="Only write the rendered prompts to this JSONL file")
]
AnswersOpt = Annotated[
    Path | None, typer.Option(help="Replay answers from this JSON file (key -> answer)")
]
CheckOpt = Annotated[
    Path | None,
    typer.Option(help="With --answers: only validate them and write retry feedback here"),
]
SourceOpt = Annotated[str, typer.Option(help="Provider name recorded for replayed answers")]
ModelOpt = Annotated[str | None, typer.Option(help="Model that produced the replayed answers")]
StoreOpt = Annotated[
    bool,
    typer.Option(
        help="Store the judgements in Neo4j; --no-store only writes the run record (e.g. to "
        "evaluate another judge without mixing its links into the graph)"
    ),
]


def _settings():
    from compliance_graph.config import get_settings

    return get_settings()


def _allow_real(settings) -> bool:
    """Real documents and assessments only from data/private/ or outside the repository."""
    from compliance_graph.config import PROJECT_ROOT
    from compliance_graph.product.documents import real_documents_allowed

    return real_documents_allowed(settings.product_dir, PROJECT_ROOT)


def _versions(settings) -> dict:
    from compliance_graph import ingest
    from compliance_graph.sources.registry import get_spec

    out = {}
    for key in ("ai_act", "mdr"):
        celex = ingest.latest_processed(get_spec(key), settings.processed_dir)
        if celex is None:
            raise typer.BadParameter(f"Run `cgraph ingest -r {key}` first.")
        out[key] = ingest.load_processed(settings.processed_dir, celex)
    return out


@product_app.command("load")
def load() -> None:
    """Load the technical file (all versions), every assessment*.json and the model/dataset
    registry (artifacts.json, if present) into Neo4j."""
    from compliance_graph.config import PROJECT_ROOT
    from compliance_graph.graph.db import open_driver
    from compliance_graph.graph.product_load import load_artifacts
    from compliance_graph.graph.product_load import load_technical_file as store
    from compliance_graph.product.artifacts import load_registry
    from compliance_graph.product.assessment import load_assessment, resolve, store_assessment
    from compliance_graph.product.documents import load_technical_file, real_documents_allowed

    settings = _settings()
    allow_real = real_documents_allowed(settings.product_dir, PROJECT_ROOT)
    docs = load_technical_file(settings.product_dir, PROJECT_ROOT, allow_real)
    section_ids = {s.id for d in docs for s in d.sections}
    versions = _versions(settings)
    assessments = [
        load_assessment(p, allow_real)
        for p in sorted(settings.product_dir.glob("assessment*.json"))
    ]
    resolved = [(a, *resolve(a, versions, section_ids)) for a in assessments]
    registry = settings.product_dir / "artifacts.json"
    artifacts = load_registry(registry, docs, allow_real) if registry.exists() else []
    with open_driver(settings) as driver:
        stats = store(driver, settings.neo4j_database, docs)
        for assessment, cited_p, cited_s, scope in resolved:
            store_assessment(driver, settings.neo4j_database, assessment, cited_p, cited_s, scope)
        if artifacts:
            a_stats = load_artifacts(driver, settings.neo4j_database, docs[0].product, artifacts)
    typer.echo(f"Loaded {stats['documents']} documents / {stats['sections']} sections.")
    if artifacts:
        typer.echo(
            f"Loaded {a_stats['artifacts']} model/dataset versions, described by "
            f"{a_stats['described_sections']} section links."
        )
    for assessment, cited_p, cited_s, scope in resolved:
        typer.echo(
            f"Assessment {assessment.id}: cites {len(cited_p)} provisions and "
            f"{len(cited_s)} sections, scope {len(scope)} provisions."
        )


@product_app.command("compare")
def compare(
    a: Annotated[str, typer.Argument(help="Baseline assessment id")] = "ASM-DA-001",
    b: Annotated[str, typer.Argument(help="What-if assessment id")] = "ASM-DA-002",
) -> None:
    """Compare two assessments (e.g. a changed intended purpose) and their effects."""
    from compliance_graph.graph.db import open_driver
    from compliance_graph.product.assessment import load_assessment
    from compliance_graph.product.compare import compare_assessments, render_comparison

    settings = _settings()
    by_id = {
        x.id: x
        for x in (
            load_assessment(p, _allow_real(settings))
            for p in settings.product_dir.glob("assessment*.json")
        )
    }
    with open_driver(settings) as driver:
        result = compare_assessments(driver, settings.neo4j_database, by_id[a], by_id[b])
    text = render_comparison(result)
    out = settings.data_dir.parent / "reports" / f"what_if_{a}_vs_{b}.md"
    out.write_text(text, encoding="utf-8")
    typer.echo(text)


@product_app.command("embed")
def embed() -> None:
    """Embed in-scope requirements and technical-file sections (stored in Neo4j)."""
    from compliance_graph.cli import _embedder
    from compliance_graph.evidence.candidates import embed_scope
    from compliance_graph.graph.db import open_driver

    settings = _settings()
    with open_driver(settings) as driver:
        stats = embed_scope(
            driver, settings.neo4j_database, settings.assessment_id, _embedder(settings)
        )
    typer.echo(f"Embedded {stats}")


def _run_judging(
    name: str,
    tasks: list,
    prompt_names: tuple[str, ...],
    *,
    provider: str | None,
    export: Path | None,
    answers: Path | None,
    check: Path | None,
    answers_source: str,
    answers_model: str | None,
    store: Callable[[Any, list], dict] | None,
) -> None:
    from compliance_graph import prompts
    from compliance_graph.evidence.judging import RunInfo
    from compliance_graph.extraction.extractor import git_rev
    from compliance_graph.providers import make_provider
    from compliance_graph.tasks import check_answers, export_tasks, run_tasks

    settings = _settings()
    if export is not None:
        typer.echo(f"Wrote {export_tasks(tasks, export)} {name} prompts to {export}")
        return
    if check is not None:
        if answers is None:
            raise typer.BadParameter("--check needs --answers")
        feedback = check_answers(tasks, json.loads(answers.read_text(encoding="utf-8")))
        failing = {k: v for k, v in feedback.items() if v is not None}
        check.write_text(json.dumps(failing, ensure_ascii=False, indent=2) + "\n", "utf-8")
        missing = sum(1 for v in failing.values() if v == "missing")
        typer.echo(
            f"{len(tasks)} tasks: {len(failing) - missing} failing, {missing} missing -> {check}"
        )
        return
    if answers is not None:
        from compliance_graph.providers.replay_provider import ReplayProvider

        if not answers_model:
            raise typer.BadParameter("--answers-model is required with --answers")
        llm = ReplayProvider.from_file(answers, name=answers_source, model=answers_model)
    else:
        llm = make_provider(settings, provider)

    started = datetime.now(UTC)
    prompt_sha = prompts.fingerprint(*prompt_names)
    run = RunInfo(
        run_id=f"{started:%Y%m%dT%H%M%SZ}-{name}-{prompt_sha[:6]}-{uuid.uuid4().hex[:6]}",
        task=name,
        provider=llm.name,
        model=llm.model,
        prompt_sha=prompt_sha,
        git_rev=git_rev(),
        started_at=started,
    )
    typer.echo(f"Judging {len(tasks)} {name} tasks with {llm.name}:{llm.model}")
    outcomes = run_tasks(tasks, llm, settings.cache_dir, name, max_retries=settings.max_retries)
    out_dir = settings.data_dir / "judgements"
    out_dir.mkdir(parents=True, exist_ok=True)
    record = {
        **run.model_dump(mode="json"),
        "outcomes": [
            {
                "key": o.key,
                "value": o.value.model_dump() if o.value is not None else None,
                "attempts": o.attempts,
                "cached": o.cached,
                "first_attempt_valid": o.first_attempt_valid,
                "error": o.error,
            }
            for o in outcomes
        ],
    }
    path = out_dir / f"{run.run_id}__{llm.model.replace('/', '_').replace(':', '_')}.json"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    stats = store(run, outcomes) if store is not None else {"stored": "no (--no-store)"}
    failed = [o for o in outcomes if o.error]
    first_ok = sum(o.first_attempt_valid for o in outcomes)
    typer.echo(
        f"{stats}; first attempt valid {first_ok}/{len(outcomes)}, failed {len(failed)} -> "
        f"{path.relative_to(settings.data_dir.parent)}"
    )
    for o in failed:
        typer.echo(f"FAILED {o.key}: {o.error}", err=True)
    if failed:
        raise typer.Exit(1)


@product_app.command("link-evidence")
def link_evidence(
    k: Annotated[int, typer.Option(help="Candidate sections per requirement")] = 8,
    provider: ProviderOpt = None,
    export: ExportOpt = None,
    answers: AnswersOpt = None,
    check: CheckOpt = None,
    answers_source: SourceOpt = "claude-code-agent",
    answers_model: ModelOpt = None,
    store: StoreOpt = True,
) -> None:
    """Propose EVIDENCES links: vector candidates, then an LLM judgement per requirement."""
    from compliance_graph.evidence.candidates import evidence_candidates
    from compliance_graph.evidence.judging import (
        EVIDENCE_PROMPTS,
        evidence_links,
        evidence_task,
        store_evidence,
    )
    from compliance_graph.graph.db import open_driver

    settings = _settings()
    product = settings.product_dir.name
    with open_driver(settings) as driver:
        db = settings.neo4j_database
        candidates = evidence_candidates(driver, db, settings.assessment_id, k)
        if not candidates:
            raise typer.BadParameter("No in-scope requirements: run `product load` and `embed`.")
        tasks = [evidence_task(c, _product_name(driver, db, product)) for c in candidates]
        _run_judging(
            "evidence",
            tasks,
            EVIDENCE_PROMPTS,
            provider=provider,
            export=export,
            answers=answers,
            check=check,
            answers_source=answers_source,
            answers_model=answers_model,
            store=(
                (
                    lambda run, outcomes: store_evidence(
                        driver, db, run, outcomes, evidence_links(candidates, outcomes)
                    )
                )
                if store
                else None
            ),
        )


@product_app.command("overlaps")
def overlaps(
    k: Annotated[int, typer.Option(help="MDR candidates per AI Act requirement")] = 4,
    provider: ProviderOpt = None,
    export: ExportOpt = None,
    answers: AnswersOpt = None,
    check: CheckOpt = None,
    answers_source: SourceOpt = "claude-code-agent",
    answers_model: ModelOpt = None,
) -> None:
    """Map in-scope AI Act requirements to overlapping MDR requirements (OVERLAPS_WITH)."""
    from compliance_graph.cli import _embedder
    from compliance_graph.evidence.overlaps import (
        OVERLAP_PROMPTS,
        embed_requirements,
        overlap_candidates,
        overlap_task,
        store_overlaps,
    )
    from compliance_graph.graph.db import open_driver

    settings = _settings()
    with open_driver(settings) as driver:
        db = settings.neo4j_database
        if check is None:  # candidates must be computed on complete, current embeddings
            embedder = _embedder(settings)
            for regulation in ("MDR", "AI Act"):
                embed_requirements(driver, db, regulation, embedder)
        pairs = overlap_candidates(driver, db, settings.assessment_id, k)
        tasks = [overlap_task(p) for p in pairs]
        _run_judging(
            "overlap",
            tasks,
            OVERLAP_PROMPTS,
            provider=provider,
            export=export,
            answers=answers,
            check=check,
            answers_source=answers_source,
            answers_model=answers_model,
            store=lambda run, outcomes: store_overlaps(driver, db, run, pairs, outcomes),
        )


@product_app.command("eval-overlaps")
def eval_overlaps() -> None:
    """Score the latest overlap judgements against evals/gold/overlaps.json."""
    from compliance_graph.evaluation.overlaps import evaluate, load_gold, render
    from compliance_graph.evidence.overlaps import overlap_candidates
    from compliance_graph.extraction.extractor import git_rev
    from compliance_graph.graph.db import open_driver

    settings = _settings()
    runs = sorted((settings.data_dir / "judgements").glob("*-overlap-*.json"))
    if not runs:
        raise typer.BadParameter("No overlap judgements yet: run `cgraph product overlaps`.")
    record = json.loads(runs[-1].read_text(encoding="utf-8"))
    relations = {
        o["key"]: o["value"]["relation"] for o in record["outcomes"] if o["value"] is not None
    }
    with open_driver(settings) as driver:
        pairs = overlap_candidates(driver, settings.neo4j_database, settings.assessment_id, k=4)
    results = evaluate(load_gold(settings.evals_dir / "gold" / "overlaps.json"), pairs, relations)
    models = [f"overlap: {record['provider']}:{record['model']}"]
    stamp = datetime.now(UTC).strftime("%Y-%m-%d_%H%M")
    out = settings.evals_dir / "results" / f"{stamp}_overlaps.md"
    out.write_text(render(results, models, git_rev()), encoding="utf-8")
    typer.echo(f"{sum(r.correct for r in results)}/{len(results)} gold pairs correct -> {out.name}")


@product_app.command("review-links")
def review_links(
    kind: Annotated[str, typer.Option(help="evidence, contradiction or overlap")] = "evidence",
    reviewer: Annotated[str | None, typer.Option(help="Name stored on review events")] = None,
    limit: Annotated[int, typer.Option(help="Review at most this many")] = 50,
) -> None:
    """Accept or reject proposed evidence, contradiction or overlap links one by one."""
    from rich.console import Console

    from compliance_graph.graph.db import open_driver
    from compliance_graph.review.links import decide_link, fetch_links, run_link_review
    from compliance_graph.review.session import default_reviewer

    if kind not in {"evidence", "contradiction", "overlap"}:
        raise typer.BadParameter("kind must be evidence, contradiction or overlap")
    settings = _settings()
    name = default_reviewer(reviewer or settings.reviewer)
    console = Console()
    with open_driver(settings) as driver:
        db = settings.neo4j_database
        items = fetch_links(driver, db, kind, limit)  # type: ignore[arg-type]
        if not items:
            console.print(f"No proposed {kind} links to review.")
            return
        summary = run_link_review(
            items,
            lambda item, decision, note: decide_link(driver, db, item, decision, name, note),
            lambda q, d: typer.prompt(q, default=d or "", show_default=bool(d)),
            console,
        )
    console.print(
        f"accepted {summary.accepted}, rejected {summary.rejected}, skipped {summary.skipped}"
    )


@product_app.command("diff-docs")
def diff_docs(
    doc_key: Annotated[str, typer.Argument(help="Document key, e.g. DA-RMF-001")],
    old: Annotated[str | None, typer.Option("--from", help="Old version")] = None,
    new: Annotated[str | None, typer.Option("--to", help="New version")] = None,
) -> None:
    """Compare two versions of a document: sections changed and evidence lost or gained."""
    from compliance_graph.config import PROJECT_ROOT
    from compliance_graph.graph.db import open_driver
    from compliance_graph.product.diff import (
        DocumentDiff,
        diff_sections,
        evidence_impact,
        render_document_diff,
    )
    from compliance_graph.product.documents import load_technical_file

    settings = _settings()
    versions = sorted(
        (
            d
            for d in load_technical_file(settings.product_dir, PROJECT_ROOT, _allow_real(settings))
            if d.doc_key == doc_key
        ),
        key=lambda d: d.valid_from,
    )
    if len(versions) < 2:
        raise typer.BadParameter(f"{doc_key} has fewer than two versions.")
    by_version = {d.version: d for d in versions}
    a = by_version[old] if old else versions[-2]
    b = by_version[new] if new else versions[-1]
    with open_driver(settings) as driver:
        impact = evidence_impact(driver, settings.neo4j_database, a.id, b.id)
    diff = DocumentDiff(
        doc_key=doc_key,
        old_version=a.version,
        new_version=b.version,
        change_note=b.change_note,
        sections=diff_sections(a, b),
        impact=impact,
    )
    path = settings.data_dir.parent / "reports" / f"{doc_key}_{a.version}_to_{b.version}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_document_diff(diff), encoding="utf-8")
    typer.echo(render_document_diff(diff))


@product_app.command("carry-evidence")
def carry_evidence() -> None:
    """Copy evidence links to identical sections in other document versions (idempotent)."""
    from compliance_graph.evidence.judging import carry_evidence_to_identical_sections
    from compliance_graph.graph.db import open_driver

    settings = _settings()
    with open_driver(settings) as driver:
        n = carry_evidence_to_identical_sections(driver, settings.neo4j_database)
    typer.echo(f"Carried over {n} evidence link(s) to identical sections.")


@product_app.command("find-contradictions")
def find_contradictions(
    per_section: Annotated[int, typer.Option(help="Most similar sections to check")] = 3,
    min_score: Annotated[float, typer.Option(help="Minimum similarity of a pair")] = 0.0,
    provider: ProviderOpt = None,
    export: ExportOpt = None,
    answers: AnswersOpt = None,
    check: CheckOpt = None,
    answers_source: SourceOpt = "claude-code-agent",
    answers_model: ModelOpt = None,
    store: StoreOpt = True,
) -> None:
    """Check pairs of similar sections from different current documents for contradictions."""
    from compliance_graph.evidence.candidates import contradiction_candidates
    from compliance_graph.evidence.judging import (
        CONTRADICTION_PROMPTS,
        contradiction_task,
        store_contradictions,
    )
    from compliance_graph.graph.db import open_driver

    settings = _settings()
    with open_driver(settings) as driver:
        db = settings.neo4j_database
        pairs = contradiction_candidates(driver, db, per_section, min_score)
        name = _product_name(driver, db, settings.product_dir.name)
        tasks = [contradiction_task(p, name) for p in pairs]
        _run_judging(
            "contradiction",
            tasks,
            CONTRADICTION_PROMPTS,
            provider=provider,
            export=export,
            answers=answers,
            check=check,
            answers_source=answers_source,
            answers_model=answers_model,
            store=(
                (lambda run, outcomes: store_contradictions(driver, db, run, outcomes))
                if store
                else None
            ),
        )


def _product_name(driver, database: str, fallback: str) -> str:
    records, _, _ = driver.execute_query(
        "MATCH (p:Product) RETURN p.name AS name LIMIT 1", database_=database
    )
    return records[0]["name"] if records else fallback


def _judging_models(driver, database: str) -> list[str]:
    records, _, _ = driver.execute_query(
        "MATCH (r:JudgingRun) RETURN DISTINCT r.task + ': ' + r.provider + ':' + r.model AS m "
        "ORDER BY m",
        database_=database,
    )
    return [r["m"] for r in records]


@product_app.command("import")
def import_document(
    source: Annotated[Path, typer.Argument(help=".docx, .pdf, .md or .txt file", exists=True)],
    product: Annotated[str, typer.Option(help="Product name (one technical file per product)")],
    doc_key: Annotated[str, typer.Option(help="Stable document key, e.g. QM-RMF-001")],
    version: Annotated[str, typer.Option(help="Document version, e.g. 2.1")],
    valid_from: Annotated[str, typer.Option(help="ISO date the version took effect")],
    doc_type: Annotated[str, typer.Option(help="e.g. risk_management, ifu, architecture")] = (
        "other"
    ),
    title: Annotated[str | None, typer.Option(help="Defaults to the document's title")] = None,
    supersedes: Annotated[str | None, typer.Option(help="Version this one replaces")] = None,
    change_note: Annotated[str | None, typer.Option(help="What changed")] = None,
    out_dir: Annotated[
        Path | None, typer.Option(help="Default: data/private/<product> (git-ignored)")
    ] = None,
    force: Annotated[bool, typer.Option(help="Overwrite an existing import")] = False,
) -> None:
    """Import a real technical-file document into the document format (text unchanged, split
    at headings, with source locations). Load it with CGRAPH_PRODUCT_DIR=<out dir> product load."""
    import re
    from datetime import date

    from rich.console import Console
    from rich.table import Table

    from compliance_graph.config import PROJECT_ROOT
    from compliance_graph.product.documents import parse_document, real_documents_allowed
    from compliance_graph.product.importers import (
        DocumentImportError,
        DocumentMeta,
        read_document,
        section_summary,
        to_markdown,
    )

    slug = re.sub(r"[^a-z0-9]+", "-", product.lower()).strip("-") or "product"
    target_dir = out_dir or PROJECT_ROOT / "data" / "private" / slug
    if not real_documents_allowed(target_dir, PROJECT_ROOT):
        raise typer.BadParameter(
            f"{target_dir} is inside the repository; real documents go to data/private/ "
            "(git-ignored) or a folder outside it."
        )
    meta = DocumentMeta(
        product=product,
        doc_key=doc_key,
        title=title,
        doc_type=doc_type,
        version=version,
        valid_from=date.fromisoformat(valid_from),
        supersedes=supersedes,
        change_note=change_note,
    )
    try:
        doc = read_document(source)
        text = to_markdown(source, doc, meta)
    except DocumentImportError as exc:
        typer.echo(f"Import failed: {exc}", err=True)
        raise typer.Exit(1) from exc
    target = target_dir / f"{doc_key}_v{version}.md"
    if target.exists() and not force:
        raise typer.BadParameter(f"{target} exists; use --force to overwrite.")
    target_dir.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    parsed = parse_document(target, allow_real=True)  # the loader must accept what we wrote

    table = Table(
        title=f"{parsed.id}: {parsed.title} ({doc.kind}, {len(parsed.sections)} sections)"
    )
    for col in ("§", "Heading", "Chars", "Source"):
        table.add_column(col)
    for section, (heading, chars, location) in zip(
        parsed.sections, section_summary(doc), strict=True
    ):
        table.add_row(section.number, heading[:70], str(chars), location)
    Console().print(table)
    if doc.dropped:
        shown = "; ".join(sorted(set(doc.dropped))[:5])
        typer.echo(f"Left out as header/footer ({len(doc.dropped)} lines): {shown}")
    typer.echo(f"-> {target}")
    typer.echo(
        "Check the sections above against the source. Then: "
        f"CGRAPH_PRODUCT_DIR={target_dir} uv run cgraph product load"
    )


@product_app.command("register-artifact")
def register_artifact(
    kind: Annotated[str, typer.Option(help="model or dataset")],
    key: Annotated[str, typer.Option(help="Stable key, e.g. note-generator")],
    version: Annotated[str, typer.Option(help="New version, e.g. 1.2")],
    content: Annotated[
        Path | None,
        typer.Option(help="Weights file or directory (dataset files) to hash", exists=True),
    ] = None,
    sha256: Annotated[str | None, typer.Option(help="Precomputed SHA-256 instead")] = None,
    released: Annotated[str | None, typer.Option(help="ISO date (default: today)")] = None,
    name: Annotated[str | None, typer.Option(help="Defaults to the earlier version's")] = None,
    supersedes: Annotated[
        str | None, typer.Option(help="Version replaced (default: the latest of this key)")
    ] = None,
    evaluated_on: Annotated[
        list[str] | None,
        typer.Option(help="Dataset version a model was evaluated on, dataset:<key>@<version>"),
    ] = None,
    change_note: Annotated[str | None, typer.Option(help="What changed")] = None,
    registry: Annotated[
        Path | None, typer.Option(help="Default: <CGRAPH_PRODUCT_DIR>/artifacts.json")
    ] = None,
    product: Annotated[
        str | None, typer.Option(help="Product name; needed to create a new registry")
    ] = None,
    synthetic: Annotated[
        bool, typer.Option(help="Mark a new registry as synthetic (default: real product)")
    ] = False,
) -> None:
    """Register a model or dataset version, e.g. as the last step of a training run. Evidence
    from sections that describe the version it replaces becomes outdated after `product load`."""
    from datetime import date

    from compliance_graph.config import PROJECT_ROOT
    from compliance_graph.product.artifacts import (
        ArtifactError,
        ArtifactVersion,
        content_sha256,
        register_version,
    )
    from compliance_graph.product.documents import real_documents_allowed

    settings = _settings()
    path = registry or settings.product_dir / "artifacts.json"
    if content is not None and sha256 is not None:
        raise typer.BadParameter("Give --content or --sha256, not both.")
    try:
        digest = content_sha256(content) if content is not None else sha256
        entry = ArtifactVersion.model_validate(
            {
                "kind": kind,
                "key": key,
                "version": version,
                "released": released or date.today().isoformat(),
                "name": name,
                "supersedes": supersedes,
                "change_note": change_note,
                "sha256": digest.lower() if digest else None,
                "evaluated_on": evaluated_on or [],
            }
        )
        result = register_version(
            path,
            entry,
            product=product,
            synthetic=synthetic,
            allow_real=real_documents_allowed(path.parent, PROJECT_ROOT),
        )
    except (ArtifactError, ValueError) as exc:
        typer.echo(f"Not registered: {exc}", err=True)
        raise typer.Exit(1) from exc
    if result.status == "unchanged":
        typer.echo(f"{result.ref} is already registered with this content; nothing changed.")
        return
    replaced = f", replaces {result.supersedes}" if result.supersedes else ""
    typer.echo(f"Registered {result.ref}{replaced} -> {path}")
    if result.sha256 is None:
        typer.echo("Warning: no content hash; pass --content so a retrain cannot reuse it.")
    typer.echo(
        "Evidence from sections describing the replaced version turns outdated once the graph "
        "is reloaded: uv run cgraph product load"
    )


@product_app.command("eval-import")
def eval_import(
    keep: Annotated[Path | None, typer.Option(help="Keep the rendered .docx/.pdf here")] = None,
) -> None:
    """Round-trip the synthetic technical file through Word and PDF and import it again."""
    import tempfile

    from compliance_graph.config import PROJECT_ROOT
    from compliance_graph.evaluation.import_roundtrip import render, run
    from compliance_graph.extraction.extractor import git_rev
    from compliance_graph.product.documents import load_technical_file

    settings = _settings()
    docs = load_technical_file(settings.product_dir, PROJECT_ROOT)
    with tempfile.TemporaryDirectory() as tmp:
        results = run(docs, keep or Path(tmp))
    stamp = datetime.now(UTC).strftime("%Y-%m-%d_%H%M")
    out = settings.evals_dir / "results" / f"{stamp}_import.md"
    out.write_text(render(results, git_rev()), encoding="utf-8")
    for fmt in ("docx", "pdf"):
        rs = [r for r in results if r.format == fmt]
        if rs:
            n = sum(r.expected for r in rs)
            typer.echo(f"{fmt}: {sum(r.texts_identical for r in rs)}/{n} section texts identical")
    typer.echo(f"-> {out.relative_to(settings.data_dir.parent)}")


@product_app.command("export-matrix")
def export_matrix(
    assessment: Annotated[str | None, typer.Option(help="Assessment id")] = None,
    as_of: Annotated[
        str | None, typer.Option(help="ISO date: law and documents in force then (default today)")
    ] = None,
    out: Annotated[Path | None, typer.Option(help="Output .xlsx path")] = None,
) -> None:
    """Write the requirements traceability matrix (Excel) for an assessment."""
    from datetime import date

    from compliance_graph.analysis.matrix import build_matrix, write_xlsx
    from compliance_graph.extraction.extractor import git_rev
    from compliance_graph.graph.db import open_driver
    from compliance_graph.legal.applicability import load_rules

    settings = _settings()
    assessment_id = assessment or settings.assessment_id
    day = date.fromisoformat(as_of) if as_of else date.today()
    rules = load_rules(settings.data_dir / "legal" / "application_rules.json")
    with open_driver(settings) as driver:
        matrix = build_matrix(driver, settings.neo4j_database, assessment_id, day, rules, git_rev())
    path = out or (
        settings.data_dir.parent
        / "reports"
        / f"traceability_{assessment_id}_{day.isoformat()}.xlsx"
    )
    write_xlsx(matrix, path)
    counts = ", ".join(f"{k} {v}" for k, v in matrix.status_counts().items() if v)
    typer.echo(f"{len(matrix.rows)} requirements ({counts}), {len(matrix.evidence)} evidence links")
    typer.echo(f"-> {path}")


@product_app.command("gap-report")
def gap_report(
    out: Annotated[Path | None, typer.Option(help="Markdown output path")] = None,
    as_of: Annotated[
        str | None,
        typer.Option(help="ISO date: report on the document versions valid on that date"),
    ] = None,
) -> None:
    """Write the gap / outdated / contradiction report for the assessment."""
    from datetime import date

    from compliance_graph.analysis.gaps import contradictions, requirement_statuses
    from compliance_graph.analysis.report import render_gap_report
    from compliance_graph.graph.db import open_driver
    from compliance_graph.product.assessment import load_assessment

    settings = _settings()
    assessment = load_assessment(settings.product_dir / "assessment.json", _allow_real(settings))
    with open_driver(settings) as driver:
        db = settings.neo4j_database
        day = date.fromisoformat(as_of) if as_of else None
        statuses = requirement_statuses(driver, db, assessment.id, as_of=day)
        found = contradictions(driver, db, assessment.product)
        models = _judging_models(driver, db)
    suffix = f"_gaps_asof_{as_of}" if as_of else "_gaps"
    path = out or settings.data_dir.parent / "reports" / f"{settings.product_dir.name}{suffix}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        render_gap_report(assessment, statuses, found, models, as_of=day), encoding="utf-8"
    )
    counts: dict[str, int] = {}
    for s in statuses:
        counts[s.status] = counts.get(s.status, 0) + 1
    typer.echo(f"{len(statuses)} requirements {counts}; {len(found)} contradictions -> {path}")


@product_app.command("eval")
def eval_planted(
    evidence_run: Annotated[
        Path | None,
        typer.Option(help="Score this evidence run record (e.g. one made with --no-store)"),
    ] = None,
    contradiction_run: Annotated[
        Path | None, typer.Option(help="Contradiction run record to score with it")
    ] = None,
    k: Annotated[int, typer.Option(help="k used for the evidence run")] = 8,
) -> None:
    """Score the gap analysis against the planted answer key (synthetic file only).

    By default the stored graph evidence is scored. With --evidence-run and
    --contradiction-run, another judge's run records are scored offline instead, under the
    same status rules, without touching the stored evidence.
    """
    from compliance_graph.analysis.gaps import Contradiction, contradictions, requirement_statuses
    from compliance_graph.evaluation.planted import (
        SectionInfo,
        evaluate,
        load_answer_key,
        render_planted_report,
        statuses_from_judgements,
    )
    from compliance_graph.evidence.candidates import evidence_candidates
    from compliance_graph.extraction.extractor import git_rev
    from compliance_graph.graph.db import open_driver

    if (evidence_run is None) != (contradiction_run is None):
        raise typer.BadParameter("Give both --evidence-run and --contradiction-run, or neither.")
    settings = _settings()
    key = load_answer_key(settings.evals_dir / "planted" / "answer_key.json")
    with open_driver(settings) as driver:
        db = settings.neo4j_database
        statuses = requirement_statuses(driver, db, settings.assessment_id)
        if evidence_run is None:
            found = contradictions(driver, db, key.product)
            models = _judging_models(driver, db)
        else:
            ev = json.loads(evidence_run.read_text(encoding="utf-8"))
            co = json.loads(contradiction_run.read_text(encoding="utf-8"))  # type: ignore[union-attr]
            candidates = {
                c.uid: [x.id for x in c.sections]
                for c in evidence_candidates(driver, db, settings.assessment_id, k)
            }
            records, _, _ = driver.execute_query(
                """
                MATCH (d:Document)-[:HAS_SECTION]->(s:Section)
                OPTIONAL MATCH (newer:Document)-[:SUPERSEDES]->(d)
                RETURN s.id AS id, s.label AS label, s.heading AS heading,
                       s.doc_key AS doc_key, s.text_sha256 AS text_sha256,
                       d.valid_to IS NULL AS current, newer.id AS superseded_by,
                       [(s)-[:DESCRIBES]->(art:Artifact)<-[:SUPERSEDES]-(next:Artifact)
                        | art.kind + ' ' + art.key + ' v' + art.version + ' (superseded '
                          + next.valid_from + ' by v' + next.version + ')'] AS stale
                """,
                database_=db,
            )
            sections = {r["id"]: SectionInfo(**dict(r)) for r in records}
            outcomes = {o["key"]: o["value"] for o in ev["outcomes"]}
            statuses = statuses_from_judgements(statuses, outcomes, candidates, sections)
            found = []
            for o in co["outcomes"]:
                if o["value"] and o["value"]["contradicts"]:
                    a, b = o["key"].split("|")
                    found.append(
                        Contradiction(
                            a=a,
                            a_label=sections[a].label,
                            b=b,
                            b_label=sections[b].label,
                            quote_a=o["value"]["quote_a"],
                            quote_b=o["value"]["quote_b"],
                            rationale=o["value"]["rationale"],
                            status="proposed",
                            model=co["model"],
                        )
                    )
            models = [
                f"evidence: {ev['provider']}:{ev['model']} (run {ev['run_id']}, not stored)",
                f"contradiction: {co['provider']}:{co['model']} (run {co['run_id']}, not stored)",
            ]
    result = evaluate(key, statuses, found)
    stamp = datetime.now(UTC).strftime("%Y-%m-%d_%H%M")
    out_dir = settings.evals_dir / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    suffix = (
        ""
        if evidence_run is None
        else "_"
        + json.loads(evidence_run.read_text(encoding="utf-8"))["model"]
        .replace("/", "_")
        .replace(":", "_")
    )
    base = out_dir / f"{stamp}_planted_gaps{suffix}"
    base.with_suffix(".md").write_text(
        render_planted_report(result, models, git_rev()), encoding="utf-8"
    )
    base.with_suffix(".json").write_text(result.model_dump_json(indent=1) + "\n", "utf-8")
    detected = sum(r.correct for r in result.entries if r.kind == "gap")
    total = sum(1 for r in result.entries if r.kind == "gap")
    typer.echo(f"planted gaps detected {detected}/{total} -> {base.name}.md")
