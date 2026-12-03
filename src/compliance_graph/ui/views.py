"""Pure transformations from analysis results to what the UI shows (tables, DOT graphs).
Kept free of Streamlit so they can be unit-tested."""

from __future__ import annotations

import textwrap
from collections import Counter
from typing import Any

from compliance_graph.analysis.gaps import STATUS_ORDER, RequirementStatus

DISCLAIMER = (
    "Research prototype. Not legal or regulatory advice, and not a substitute for a notified "
    "body or a regulatory expert. The Doku-Assistent technical file is synthetic; requirement "
    "extractions and evidence links are machine-proposed unless marked accepted."
)

STATUS_COLOURS = {
    "gap": "#f8d7da",
    "outdated": "#ffe5cc",
    "partial": "#fff3cd",
    "covered": "#d1e7dd",
    "not_assessed": "#e2e3e5",
    "not_applicable": "#f1f3f5",
}

STATUS_HELP = {
    "covered": "a current document section fully evidences it",
    "partial": "only partial evidence in current documents",
    "outdated": "evidence only in superseded document versions, or about a replaced "
    "model/dataset version",
    "gap": "judged, and no evidence in any version",
    "not_assessed": "never judged by an evidence-linking run",
    "not_applicable": "the assessment assigns it to another party, or it is a permission",
}


def status_counts(statuses: list[RequirementStatus]) -> dict[str, int]:
    counts = Counter(s.status for s in statuses)
    return {status: counts.get(status, 0) for status in STATUS_ORDER}


def status_rows(
    statuses: list[RequirementStatus], extra: dict[str, dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """One row per requirement, worst status first. ``extra`` adds columns by uid."""
    order = {status: i for i, status in enumerate(STATUS_ORDER)}
    rows = []
    for s in sorted(statuses, key=lambda s: (order[s.status], s.regulation, s.canonical_id)):
        current = [e for e in s.evidence if e.status != "rejected" and e.valid]
        old = [e for e in s.evidence if e.status != "rejected" and not e.valid]
        rows.append(
            {
                "status": s.status,
                "regulation": s.regulation,
                "provision": s.quoted_path,
                "actor": s.actor,
                "modality": s.modality,
                "statement": s.statement,
                "evidence (current)": ", ".join(f"{e.label} ({e.strength})" for e in current),
                "evidence (superseded or stale)": ", ".join(
                    e.label + (f" [stale: {'; '.join(e.stale)}]" if e.stale else "") for e in old
                ),
                "review": s.review_status,
                "id": s.uid,
                **(extra or {}).get(s.uid, {}),
            }
        )
    return rows


def _esc(text: str | None, width: int = 38, max_lines: int = 4) -> str:
    """A DOT label: wrapped, shortened, quotes and backslashes escaped."""
    lines = textwrap.wrap(" ".join((text or "").split()), width) or [""]
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][: width - 1] + "…"
    return "\\n".join(line.replace("\\", "\\\\").replace('"', '\\"') for line in lines)


def neighbourhood_dot(n: dict[str, Any]) -> str:
    """Graphviz DOT for a requirement's neighbourhood (see data.requirement_neighbourhood)."""
    out = [
        "digraph G {",
        '  rankdir=LR; bgcolor="transparent"; nodesep=0.25; ranksep=0.6;',
        '  node [fontname="Helvetica", fontsize=10, style="filled,rounded", shape=box];',
        '  edge [fontname="Helvetica", fontsize=9, color="#6c757d"];',
        f'  ver [label="{_esc(n["text_version"])}\\n({n["version_kind"]})", '
        'shape=cylinder, style=filled, fillcolor="#e7f1ff"];',
        f'  prov [label="{_esc(n["regulation"] + " " + n["provision"])}", '
        'shape=note, style=filled, fillcolor="#cfe2ff"];',
        f'  req [label="{_esc(n["statement"], 44, 5)}\\n[{n["actor"]} · {n["modality"]} · '
        f'{n["review_status"]}]", fillcolor="#fff", color="#0d6efd", penwidth=2];',
        '  ver -> prov [label="HAS_PROVISION"]; req -> prov [label="QUOTES"];',
    ]
    seen: set[str] = set()
    for i, e in enumerate(n["evidence"]):
        if e["copied"] and not e["current"]:
            continue  # a copy onto an identical superseded section adds nothing to the picture
        colour = "#d1e7dd" if e["strength"] == "full" else "#fff3cd"
        style = "filled,rounded" if e["current"] else "filled,rounded,dashed"
        version_note = "" if e["current"] else "\\n(superseded)"
        out.append(
            f'  s{i} [label="{_esc(e["label"] + " " + e["heading"])}{version_note}", '
            f'fillcolor="{colour}", style="{style}"];'
        )
        out.append(f'  s{i} -> req [label="EVIDENCES\\n{e["strength"]}, {e["status"]}"];')
        seen.add(e["id"])
        for j, art in enumerate(e.get("artifacts", [])):
            node = f"a{i}_{j}"
            stale = art["replaced_by"] is not None
            note = f"\\nreplaced by {art['replaced_by']}" if stale else ""
            out.append(
                f'  {node} [label="{_esc(art["label"])}{note}", shape=component, '
                f'fillcolor="{"#ffe5cc" if stale else "#e9ecef"}"];'
            )
            colour = "#fd7e14" if stale else "#6c757d"
            out.append(
                f'  s{i} -> {node} [label="DESCRIBES{" (stale)" if stale else ""}", '
                f'color="{colour}", fontcolor="{colour}"];'
            )
        for j, c in enumerate(e["contradicts"]):
            node = f"c{i}_{j}"
            out.append(f'  {node} [label="{_esc(c["label"])}", fillcolor="#f8d7da"];')
            out.append(
                f'  s{i} -> {node} [label="CONTRADICTS", color="#dc3545", '
                'fontcolor="#dc3545", dir=both];'
            )
    for i, o in enumerate(n["overlaps"]):
        out.append(
            f'  o{i} [label="{_esc(o["provision"])}\\n{_esc(o["statement"], 38, 2)}", '
            'fillcolor="#e0cffc"];'
        )
        out.append(f'  req -> o{i} [label="OVERLAPS_WITH\\n{o["relation"]}", dir=both];')
    if not n["evidence"]:
        out.append('  none [label="no evidence linked", shape=plaintext, style=""];')
        out.append("  none -> req [style=dotted, arrowhead=none];")
    out.append("}")
    return "\n".join(out)


def highlight(text: str, quote: str | None) -> str:
    """Markdown with the quote in bold (verbatim match only)."""
    if not quote or quote not in text:
        return text
    start = text.index(quote)
    return f"{text[:start]}**{quote}**{text[start + len(quote) :]}"
