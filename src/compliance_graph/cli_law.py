"""`cgraph law ...`: version history, application dates and "as of" queries (Phase 3)."""

from __future__ import annotations

from datetime import date
from itertools import pairwise
from pathlib import Path
from typing import Annotated

import typer

law_app = typer.Typer(
    help="Version history of the regulations and 'as of' queries.", no_args_is_help=True
)


@law_app.command("versions")
def versions(
    regulation: Annotated[str, typer.Option("--regulation", "-r", help="ai_act or mdr")],
    graph: Annotated[bool, typer.Option(help="Load all versions and link them in Neo4j")] = True,
) -> None:
    """Diff consecutive text versions; write reports/<regulation>_changes.md; link in Neo4j."""
    from compliance_graph import ingest
    from compliance_graph.config import get_settings
    from compliance_graph.sources.registry import get_spec
    from compliance_graph.versions import chain, diff_versions, render_changes

    settings = get_settings()
    spec = get_spec(regulation)
    ordered = chain(ingest.all_processed(spec, settings.processed_dir))
    if len(ordered) < 2:
        raise typer.BadParameter(f"Need at least two processed versions of {regulation}.")
    diffs = [diff_versions(a, b) for a, b in pairwise(ordered)]
    out = settings.data_dir.parent / "reports" / f"{regulation}_changes.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_changes(diffs, spec.short_name), encoding="utf-8")
    for d in diffs:
        typer.echo(f"{d.old_celex} -> {d.new_celex}: {len(d.material())} material change(s)")
    typer.echo(f"-> {out.relative_to(settings.data_dir.parent)}")
    if graph:
        from compliance_graph.graph.db import open_driver
        from compliance_graph.graph.load import load_regulation_version
        from compliance_graph.graph.versions import link_versions

        with open_driver(settings) as driver:
            for v in ordered:
                load_regulation_version(driver, settings.neo4j_database, v)
            stats = link_versions(driver, settings.neo4j_database, ordered, diffs)
        typer.echo(f"Linked in Neo4j: {stats}")


def _verified_rules(settings):
    from compliance_graph import ingest
    from compliance_graph.legal.applicability import load_rules, verify_rules
    from compliance_graph.sources.registry import get_spec

    rules = load_rules(settings.data_dir / "legal" / "application_rules.json")
    versions = {
        v.celex: v
        for key in ("ai_act", "mdr")
        for v in ingest.all_processed(get_spec(key), settings.processed_dir)
    }
    problems = verify_rules(rules, versions)
    if problems:
        for p in problems:
            typer.echo(f"  - {p}", err=True)
        raise typer.Exit(1)
    return rules, versions


@law_app.command("rules")
def rules_cmd() -> None:
    """Verify the curated application rules against the stored texts and load them."""
    from compliance_graph.graph.db import open_driver
    from compliance_graph.graph.load import provision_uid

    settings = _settings()
    rules, versions = _verified_rules(settings)
    rows = []
    for rule in rules.rules:
        version = versions[rule.version]
        covered = [
            provision_uid(version.celex, p.canonical_id)
            for p in version.provisions
            if p.kind == "article"
            and (not rule.divisions or p.division in rule.divisions)
            and p.canonical_id
            not in {e.split(".")[0] for e in rule.except_provisions if "." not in e}
        ]
        rows.append(
            {
                "id": rule.id,
                "props": {
                    "condition": rule.condition,
                    "condition_key": rule.condition_key,
                    "applies_from": rule.applies_from.isoformat(),
                    "quote": rule.quote,
                    "divisions": rule.divisions,
                    "except_provisions": rule.except_provisions,
                    "note": rule.note,
                    "method": rules.method,
                },
                "stated_in": provision_uid(version.celex, rule.provision),
                "covers": covered,
            }
        )
    with open_driver(settings) as driver:
        driver.execute_query(
            """
            UNWIND $rows AS row
            MERGE (rule:ApplicationRule {id: row.id})
            SET rule += row.props
            WITH rule, row
            MATCH (p:Provision {uid: row.stated_in})
            MERGE (rule)-[:STATED_IN]->(p)
            WITH rule, row
            UNWIND row.covers AS uid
            MATCH (a:Provision {uid: uid})
            MERGE (rule)-[:APPLIES_TO]->(a)
            """,
            rows=rows,
            database_=settings.neo4j_database,
        )
    for rule in rules.rules:
        typer.echo(f"{rule.id}: {rule.condition_key} from {rule.applies_from} ({rule.version})")


def _settings():
    from compliance_graph.config import get_settings

    return get_settings()


@law_app.command("asof")
def asof(
    on: Annotated[str, typer.Option("--date", help="ISO date, e.g. 2027-09-01")],
    out: Annotated[Path | None, typer.Option(help="Also write the answer as markdown")] = None,
) -> None:
    """What applied on a date: text versions in force, application of the assessed
    requirements, and the technical-file documents valid then."""
    from compliance_graph.analysis.asof import answer_as_of, render_as_of
    from compliance_graph.graph.db import open_driver

    settings = _settings()
    day = date.fromisoformat(on)
    rules, _ = _verified_rules(settings)
    with open_driver(settings) as driver:
        answer = answer_as_of(driver, settings.neo4j_database, settings.assessment_id, day, rules)
    text = render_as_of(answer)
    typer.echo(text)
    if out is not None:
        out.write_text(text, encoding="utf-8")
