"""Review decisions in the graph. Nothing is deleted: decisions are ReviewEvent nodes, and an
edit creates a human-authored Requirement that REVISES the LLM one (which becomes superseded).
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from neo4j import Driver
from pydantic import BaseModel

from compliance_graph.extraction.quotes import is_verbatim

Decision = Literal["accepted", "rejected"]


class ReviewItem(BaseModel):
    uid: str
    regulation: str
    unit_path: str
    quoted_path: str
    unit_uid: str
    unit_provision_uid: str
    unit_text: str
    statement: str
    actor: str
    actor_explicit: bool
    modality: str
    source_quote: str
    references: list[str]
    model: str | None


class RequirementEdit(BaseModel):
    statement: str
    actor: str
    actor_explicit: bool
    modality: str
    source_quote: str


class ReviewError(ValueError):
    """The review action is invalid (e.g. an edited quote that is not verbatim)."""


def fetch_queue(
    driver: Driver, database: str, regulation: str | None = None, limit: int | None = None
) -> list[ReviewItem]:
    records, _, _ = driver.execute_query(
        """
        MATCH (p:Provision)-[:STATES]->(r:Requirement {review_status: 'proposed'})
        MATCH (r)-[:QUOTES]->(q:Provision)
        WHERE $regulation IS NULL OR p.regulation = $regulation
        RETURN r.uid AS uid, p.regulation AS regulation, p.path AS unit_path,
               q.path AS quoted_path, r.unit_uid AS unit_uid, p.uid AS unit_provision_uid,
               p.full_text AS unit_text, r.statement AS statement, r.actor AS actor,
               r.actor_explicit AS actor_explicit, r.modality AS modality,
               r.source_quote AS source_quote,
               coalesce(r.references_text, []) AS references, r.model AS model
        ORDER BY regulation, p.celex, r.created_at, p.uid, r.quote_start
        LIMIT coalesce($limit, 100000)
        """,
        regulation=regulation,
        limit=limit,
        database_=database,
    )
    return [ReviewItem.model_validate(dict(r)) for r in records]


def _event(decision: str, reviewer: str, note: str | None, now: str) -> dict[str, Any]:
    return {
        "id": f"rev_{uuid.uuid4().hex[:16]}",
        "decision": decision,
        "reviewer": reviewer,
        "at": now,
        "note": note,
    }


def record_decision(
    driver: Driver,
    database: str,
    uid: str,
    decision: Decision,
    reviewer: str,
    note: str | None = None,
) -> None:
    now = datetime.now(UTC).isoformat()
    records, _, _ = driver.execute_query(
        """
        MATCH (r:Requirement {uid: $uid, review_status: 'proposed'})
        CREATE (e:ReviewEvent $event)
        CREATE (r)-[:REVIEWED]->(e)
        SET r.review_status = $decision, r.reviewed_by = $reviewer, r.reviewed_at = $now
        RETURN r.uid AS uid
        """,
        uid=uid,
        event=_event(decision, reviewer, note, now),
        decision=decision,
        reviewer=reviewer,
        now=now,
        database_=database,
    )
    if not records:
        raise ReviewError(f"{uid} is not a proposed requirement (already reviewed?)")


def record_edit(
    driver: Driver,
    database: str,
    item: ReviewItem,
    edit: RequirementEdit,
    reviewer: str,
    note: str | None = None,
) -> str:
    """Store a corrected requirement; returns the new uid."""
    if not is_verbatim(edit.source_quote, item.unit_text):
        raise ReviewError("The edited quote is not a verbatim substring of the provision text.")
    now = datetime.now(UTC).isoformat()
    key = "|".join(
        [item.uid, edit.statement, edit.actor, edit.modality, edit.source_quote, now, "human"]
    )
    new_uid = "req_h" + hashlib.sha256(key.encode()).hexdigest()[:19]
    start = item.unit_text.find(edit.source_quote)
    records, _, _ = driver.execute_query(
        """
        MATCH (orig:Requirement {uid: $orig_uid, review_status: 'proposed'})
        MATCH (unit:Provision {uid: $unit_provision_uid})
        MATCH path = (unit)-[:HAS_PART*0..]->(q:Provision)
        WHERE q.full_text CONTAINS $quote
        WITH orig, unit, q ORDER BY length(path) DESC LIMIT 1
        CREATE (new:Requirement {
            uid: $new_uid, statement: $statement, actor: $actor,
            actor_explicit: $actor_explicit, modality: $modality, source_quote: $quote,
            quote_start: $start, quote_end: $end, unit_uid: orig.unit_uid,
            references_text: orig.references_text, extraction_method: 'human', model: null,
            review_status: 'accepted', reviewed_by: $reviewer, reviewed_at: $now,
            created_at: $now, recorded_at: $now})
        CREATE (unit)-[:STATES]->(new)
        CREATE (new)-[:QUOTES]->(q)
        CREATE (new)-[:REVISES]->(orig)
        CREATE (e:ReviewEvent $event)
        CREATE (orig)-[:REVIEWED]->(e)
        CREATE (new)-[:REVIEWED]->(e)
        SET orig.review_status = 'superseded', orig.reviewed_by = $reviewer,
            orig.reviewed_at = $now
        WITH orig, new
        OPTIONAL MATCH (orig)-[:ACTOR_BASIS]->(basis)
        FOREACH (b IN CASE WHEN basis IS NOT NULL AND NOT $actor_explicit
                           AND $actor = orig.actor THEN [basis] ELSE [] END |
          CREATE (new)-[:ACTOR_BASIS]->(b))
        RETURN new.uid AS uid
        """,
        orig_uid=item.uid,
        unit_provision_uid=item.unit_provision_uid,
        quote=edit.source_quote,
        new_uid=new_uid,
        statement=edit.statement,
        actor=edit.actor,
        actor_explicit=edit.actor_explicit,
        modality=edit.modality,
        start=start,
        end=start + len(edit.source_quote),
        reviewer=reviewer,
        now=now,
        event=_event("edited", reviewer, note, now),
        database_=database,
    )
    if not records:
        raise ReviewError(f"{item.uid} is not a proposed requirement (already reviewed?)")
    return records[0]["uid"]
