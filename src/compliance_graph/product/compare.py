"""Compare two assessments ("what if the intended purpose changes")."""

from __future__ import annotations

from collections import Counter

from neo4j import Driver
from pydantic import BaseModel

from compliance_graph.analysis.gaps import requirement_statuses
from compliance_graph.product.assessment import Assessment


class AssessmentComparison(BaseModel):
    a: Assessment
    b: Assessment
    cites_only_a: list[str]
    cites_only_b: list[str]
    cites_both: list[str]
    scope_only_a: list[str]
    scope_only_b: list[str]
    status_a: dict[str, int]
    status_b: dict[str, int]
    status_changes: list[tuple[str, str, str]]  # (requirement, status in a, status in b)


def _cited_paths(driver: Driver, database: str, assessment_id: str) -> dict[str, str]:
    records, _, _ = driver.execute_query(
        """
        MATCH (:Assessment {id: $id})-[:CITES]->(c)
        RETURN coalesce(c.uid, c.id) AS key,
               coalesce(c.regulation + ' ' + c.path, c.label) AS label
        """,
        id=assessment_id,
        database_=database,
        routing_="r",
    )
    return {r["key"]: r["label"] for r in records}


def compare_assessments(
    driver: Driver, database: str, a: Assessment, b: Assessment
) -> AssessmentComparison:
    cites_a = _cited_paths(driver, database, a.id)
    cites_b = _cited_paths(driver, database, b.id)
    scope_a = {f"{k}:{c}" for k, ids in a.scope.items() for c in ids}
    scope_b = {f"{k}:{c}" for k, ids in b.scope.items() for c in ids}
    statuses_a = {s.uid: s for s in requirement_statuses(driver, database, a.id)}
    statuses_b = {s.uid: s for s in requirement_statuses(driver, database, b.id)}
    changes = []
    for uid in sorted(set(statuses_a) | set(statuses_b)):
        sa, sb = statuses_a.get(uid), statuses_b.get(uid)
        if (sa.status if sa else None) != (sb.status if sb else None):
            ref = sa or sb
            label = f"{ref.regulation} {ref.quoted_path}: {ref.statement[:90]}"  # type: ignore[union-attr]
            changes.append(
                (label, sa.status if sa else "out of scope", sb.status if sb else "out of scope")
            )
    return AssessmentComparison(
        a=a,
        b=b,
        cites_only_a=sorted(cites_a[k] for k in set(cites_a) - set(cites_b)),
        cites_only_b=sorted(cites_b[k] for k in set(cites_b) - set(cites_a)),
        cites_both=sorted(cites_a[k] for k in set(cites_a) & set(cites_b)),
        scope_only_a=sorted(scope_a - scope_b),
        scope_only_b=sorted(scope_b - scope_a),
        status_a=dict(Counter(s.status for s in statuses_a.values())),
        status_b=dict(Counter(s.status for s in statuses_b.values())),
        status_changes=changes,
    )


def render_comparison(c: AssessmentComparison) -> str:
    def bullets(items: list[str]) -> list[str]:
        return [f"- {i}" for i in items] or ["- (none)"]

    lines = [
        f"# What if: {c.a.id} vs {c.b.id} ({c.a.product})",
        "",
        "> Research prototype, not legal or regulatory advice. Both assessments are reasoned "
        "and conditional on their stated assumptions; neither is a classification decision.",
        "",
        f"**{c.b.id} asks:** {c.b.question}",
        "",
        f"## Assumptions of {c.a.id}",
        "",
        *bullets(c.a.assumptions),
        "",
        f"## Assumptions of {c.b.id}",
        "",
        *bullets(c.b.assumptions),
        "",
        "## Legal basis cited",
        "",
        f"Only in {c.a.id}:",
        *bullets(c.cites_only_a),
        "",
        f"Only in {c.b.id}:",
        *bullets(c.cites_only_b),
        "",
        "Cited by both:",
        *bullets(c.cites_both),
        "",
        "## Conclusions",
        "",
        f"- **{c.a.id}:** {c.a.conclusion}",
        f"- **{c.b.id}:** {c.b.conclusion}",
        "",
        "## Effect on the assessed requirements",
        "",
        f"Scope only in {c.a.id}: {', '.join(c.scope_only_a) or 'none'}; "
        f"only in {c.b.id}: {', '.join(c.scope_only_b) or 'none'}.",
        "",
        f"Statuses {c.a.id}: {c.status_a}",
        f"Statuses {c.b.id}: {c.status_b}",
        "",
    ]
    if c.status_changes:
        lines += ["| Requirement | " + c.a.id + " | " + c.b.id + " |", "|---|---|---|"]
        lines += [f"| {r} | {x} | {y} |" for r, x, y in c.status_changes]
    else:
        lines.append(
            "No requirement changes status: the requirement set and the evidence are the same, "
            "so the difference lies in the classification basis and its consequences named "
            f"in the reasoning of {c.b.id}."
        )
    lines += ["", f"## Reasoning of {c.b.id}", ""]
    for step in c.b.reasoning:
        lines.append(f"- {step.text} [{'; '.join(step.cites)}]")
    return "\n".join(lines) + "\n"
