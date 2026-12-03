"""Markdown gap report for one product assessment."""

from __future__ import annotations

from collections import Counter
from datetime import date

from compliance_graph.analysis.gaps import STATUS_ORDER, Contradiction, RequirementStatus
from compliance_graph.product.assessment import Assessment

_TITLES = {
    "gap": "Gaps: no evidence in any document version",
    "outdated": "Outdated: evidence only in superseded document versions or about replaced "
    "model/dataset versions",
    "partial": "Partially evidenced",
    "covered": "Covered",
    "not_assessed": "Not assessed (no successful evidence judgement)",
    "not_applicable": "Not applicable (other party's duty or a permission)",
}


def _esc(text: str | None, limit: int = 160) -> str:
    text = (text or "").replace("|", "\\|").replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def render_gap_report(
    assessment: Assessment,
    statuses: list[RequirementStatus],
    contradictions: list[Contradiction],
    models: list[str],
    as_of: date | None = None,
) -> str:
    title = f"# Gap report: {assessment.product}"
    if as_of is not None:
        title += f" (as of {as_of.isoformat()}: document versions valid on that date)"
    lines = [
        title,
        "",
        "> Research prototype, not legal or regulatory advice and not a substitute for a "
        "notified body or regulatory expert. The technical file is synthetic. Every finding "
        "below is machine-proposed (status *proposed*) until a person reviews it.",
        "",
        f"Assessment `{assessment.id}`: {assessment.question}",
        "",
        "**Assumptions**",
        "",
        *[f"- {a}" for a in assessment.assumptions],
        "",
        f"**Conclusion (conditional on the assumptions):** {assessment.conclusion}",
        "",
        f"Evidence and contradictions judged by: {', '.join(models) or 'n/a'}.",
        "",
        "## Summary",
        "",
        "| Regulation | Requirements | Gap | Outdated | Partial | Covered | Not assessed | "
        "Not applicable |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for regulation in sorted({s.regulation for s in statuses}):
        subset = [s for s in statuses if s.regulation == regulation]
        c = Counter(s.status for s in subset)
        lines.append(
            f"| {regulation} | {len(subset)} | {c['gap']} | {c['outdated']} | {c['partial']} | "
            f"{c['covered']} | {c['not_assessed']} | {c['not_applicable']} |"
        )
    c = Counter(s.status for s in statuses)
    lines += [
        f"| **All** | {len(statuses)} | {c['gap']} | {c['outdated']} | {c['partial']} | "
        f"{c['covered']} | {c['not_assessed']} | {c['not_applicable']} |",
        "",
        f"Applicability: {assessment.applies_to.rationale}",
        "",
        f"Contradictions between current documents: **{len(contradictions)}**.",
        "",
    ]
    if contradictions:
        lines += ["## Contradictions", ""]
        for x in contradictions:
            lines += [
                f"- **{x.a_label}** vs **{x.b_label}** ({x.status}): {_esc(x.rationale, 400)}",
                f"  - A: “{_esc(x.quote_a, 300)}”",
                f"  - B: “{_esc(x.quote_b, 300)}”",
            ]
        lines.append("")
    for status in STATUS_ORDER:
        subset = [s for s in statuses if s.status == status]
        if not subset:
            continue
        lines += [f"## {_TITLES[status]} ({len(subset)})", ""]
        if status in {"covered", "partial", "outdated"}:
            lines += ["| Provision | Requirement | Evidence |", "|---|---|---|"]
            for s in subset:
                refs = [e for e in s.evidence if e.status != "rejected"]
                if status != "outdated":
                    refs = [e for e in refs if e.valid]
                ev = "; ".join(
                    f"{e.label} ({e.strength}"
                    + (f", superseded by {e.superseded_by}" if e.superseded_by else "")
                    + (f", stale: describes {'; '.join(e.stale)}" if e.stale else "")
                    + ")"
                    for e in refs
                )
                lines.append(f"| {s.regulation} {s.quoted_path} | {_esc(s.statement)} | {ev} |")
        else:
            lines += ["| Provision | Requirement |", "|---|---|"]
            for s in subset:
                lines.append(f"| {s.regulation} {s.quoted_path} | {_esc(s.statement)} |")
        lines.append("")
    return "\n".join(lines)
