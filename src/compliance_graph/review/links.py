"""Human review of proposed links: EVIDENCES, CONTRADICTS and OVERLAPS_WITH.

A decision sets the link's status (accepted / rejected), records reviewer and time, and adds a
ReviewEvent node connected to both ends of the link. Evidence links carried over to identical
sections in other document versions follow the decision on their source link.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from neo4j import Driver
from pydantic import BaseModel
from rich.console import Console
from rich.panel import Panel
from rich.text import Text

LinkKind = Literal["evidence", "contradiction", "overlap"]
LinkDecision = Literal["accepted", "rejected"]

_QUERIES: dict[str, str] = {
    "evidence": """
        MATCH (s:Section)-[e:EVIDENCES]->(r:Requirement)-[:QUOTES]->(q:Provision)
        WHERE e.status = 'proposed' AND e.copied_from IS NULL
        RETURN elementId(e) AS id, 'evidence' AS kind,
               q.regulation + ' ' + q.path + ' — ' + r.statement AS target,
               s.label + ' — ' + s.heading AS source, s.text AS source_text,
               e.quote AS quote, e.strength AS label, e.rationale AS rationale,
               e.provider + ':' + e.model AS proposed_by
        ORDER BY q.uid, s.id LIMIT $limit
    """,
    "contradiction": """
        MATCH (a:Section)-[c:CONTRADICTS]->(b:Section) WHERE c.status = 'proposed'
        RETURN elementId(c) AS id, 'contradiction' AS kind,
               b.label + ' — ' + b.text AS target, a.label + ' — ' + a.heading AS source,
               a.text AS source_text, c.quote_a AS quote, 'contradicts' AS label,
               c.rationale + ' | B says: “' + c.quote_b + '”' AS rationale,
               c.provider + ':' + c.model AS proposed_by
        ORDER BY a.id LIMIT $limit
    """,
    "overlap": """
        MATCH (a:Requirement)-[o:OVERLAPS_WITH]->(m:Requirement) WHERE o.status = 'proposed'
        MATCH (a)-[:QUOTES]->(qa:Provision), (m)-[:QUOTES]->(qm:Provision)
        RETURN elementId(o) AS id, 'overlap' AS kind,
               'MDR ' + qm.path + ' — ' + m.statement AS target,
               'AI Act ' + qa.path AS source, a.statement AS source_text,
               null AS quote, o.relation AS label, o.rationale AS rationale,
               o.provider + ':' + o.model AS proposed_by
        ORDER BY qa.uid, qm.uid LIMIT $limit
    """,
}


class LinkItem(BaseModel):
    id: str
    kind: LinkKind
    source: str
    source_text: str
    target: str
    quote: str | None
    label: str
    rationale: str | None
    proposed_by: str | None


def fetch_links(driver: Driver, database: str, kind: LinkKind, limit: int) -> list[LinkItem]:
    records, _, _ = driver.execute_query(
        _QUERIES[kind], limit=limit, database_=database, routing_="r"
    )
    return [LinkItem(**dict(r)) for r in records]


def decide_link(
    driver: Driver,
    database: str,
    item: LinkItem,
    decision: LinkDecision,
    reviewer: str,
    note: str | None = None,
) -> int:
    """Returns the number of links updated (the link plus any carried-over copies)."""
    now = datetime.now(UTC).isoformat()
    records, _, _ = driver.execute_query(
        """
        MATCH (x)-[link]->(y) WHERE elementId(link) = $id AND link.status = 'proposed'
        SET link.status = $decision, link.reviewed_by = $reviewer, link.reviewed_at = $now
        CREATE (ev:ReviewEvent {id: $event_id, decision: $decision, reviewer: $reviewer,
                                at: $now, note: $note, link_type: type(link)})
        CREATE (ev)-[:ABOUT]->(x), (ev)-[:ABOUT]->(y)
        WITH link, x, y
        OPTIONAL MATCH (:Section)-[copy:EVIDENCES {copied_from: x.id}]->(y)
        WHERE type(link) = 'EVIDENCES' AND copy.status = 'proposed'
        SET copy.status = $decision, copy.reviewed_by = $reviewer, copy.reviewed_at = $now
        RETURN 1 + count(copy) AS updated
        """,
        id=item.id,
        decision=decision,
        reviewer=reviewer,
        now=now,
        note=note,
        event_id=f"rev_{uuid.uuid4().hex[:16]}",
        database_=database,
    )
    if not records:
        raise ValueError(f"Link {item.id} is not proposed (already reviewed?)")
    return records[0]["updated"]


def render_link(item: LinkItem, index: int, total: int) -> Panel:
    body = Text()
    body.append(f"{item.target}\n\n", style="bold")
    body.append(f"{item.source}  [{item.label}]  proposed by {item.proposed_by}\n\n")
    start = item.source_text.find(item.quote) if item.quote else -1
    if start >= 0:
        end = start + len(item.quote or "")
        body.append(item.source_text[:start])
        body.append(item.source_text[start:end], style="black on yellow")
        body.append(item.source_text[end:])
    else:
        body.append(item.source_text)
    if item.rationale:
        body.append(f"\n\nRationale: {item.rationale}", style="italic")
    return Panel(
        body, title=f"[{index}/{total}] {item.kind}", subtitle="a=accept r=reject s=skip q=quit"
    )


@dataclass
class LinkReviewSummary:
    accepted: int = 0
    rejected: int = 0
    skipped: int = 0


def run_link_review(
    items: list[LinkItem],
    decide: Callable[[LinkItem, LinkDecision, str | None], int],
    ask: Callable[[str, str | None], str],
    console: Console,
) -> LinkReviewSummary:
    summary = LinkReviewSummary()
    for i, item in enumerate(items, start=1):
        console.print(render_link(item, i, len(items)))
        while (choice := ask("decision (a/r/s/q)", "a").strip()) not in {"a", "r", "s", "q"}:
            pass
        if choice == "q":
            break
        if choice == "s":
            summary.skipped += 1
            continue
        note = ask("note (optional)", "").strip() or None
        if choice == "a":
            decide(item, "accepted", note)
            summary.accepted += 1
        else:
            decide(item, "rejected", note)
            summary.rejected += 1
    return summary
