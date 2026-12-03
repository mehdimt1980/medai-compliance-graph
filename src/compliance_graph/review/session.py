"""Interactive review loop. I/O is injected so the loop can be tested without a terminal."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from compliance_graph.extraction.schema import ACTORS, MODALITIES
from compliance_graph.review.store import (
    Decision,
    RequirementEdit,
    ReviewError,
    ReviewItem,
)

Ask = Callable[[str, str | None], str]  # (question, default) -> answer


class ReviewBackend(Protocol):
    def decide(self, item: ReviewItem, decision: Decision, note: str | None) -> None: ...
    def edit(self, item: ReviewItem, edit: RequirementEdit, note: str | None) -> str: ...


@dataclass
class ReviewSummary:
    accepted: int = 0
    rejected: int = 0
    edited: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


def default_reviewer(configured: str | None) -> str:
    if configured:
        return configured
    try:
        name = subprocess.run(
            ["git", "config", "user.name"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        name = ""
    if not name:
        raise ReviewError("No reviewer name: pass --reviewer or set CGRAPH_REVIEWER.")
    return name


def render_item(item: ReviewItem, index: int, total: int) -> Panel:
    body = Text()
    body.append(f"{item.statement}\n\n", style="bold")
    actor = item.actor + ("" if item.actor_explicit else " (implicit)")
    body.append(f"actor: {actor}   modality: {item.modality}")
    if item.references:
        body.append(f"   references: {', '.join(item.references)}")
    body.append(f"\nquoted provision: {item.quoted_path}   model: {item.model}\n\n")
    start = item.unit_text.find(item.source_quote)
    if start < 0:
        body.append(item.unit_text)
        body.append("\n\n[quote not found in provision text]", style="bold red")
    else:
        end = start + len(item.source_quote)
        body.append(item.unit_text[:start])
        body.append(item.unit_text[start:end], style="black on yellow")
        body.append(item.unit_text[end:])
    title = f"[{index}/{total}] {item.regulation} {item.unit_path}"
    return Panel(body, title=title, subtitle="a=accept e=edit r=reject s=skip q=quit")


def _choice(ask: Ask, question: str, options: tuple[str, ...], default: str) -> str:
    while True:
        answer = ask(f"{question} ({'/'.join(options)})", default).strip()
        if answer in options:
            return answer


def _ask_edit(item: ReviewItem, ask: Ask) -> RequirementEdit:
    explicit = _choice(ask, "actor named in text?", ("y", "n"), "y" if item.actor_explicit else "n")
    return RequirementEdit(
        statement=ask("statement", item.statement).strip(),
        actor=_choice(ask, "actor", ACTORS, item.actor),
        actor_explicit=explicit == "y",
        modality=_choice(ask, "modality", MODALITIES, item.modality),
        source_quote=ask("source quote (verbatim)", item.source_quote),
    )


def run_review(
    items: list[ReviewItem],
    backend: ReviewBackend,
    ask: Ask,
    console: Console,
) -> ReviewSummary:
    summary = ReviewSummary()
    for i, item in enumerate(items, start=1):
        console.print(render_item(item, i, len(items)))
        action = _choice(ask, "decision", ("a", "e", "r", "s", "q"), "a")
        if action == "q":
            break
        if action == "s":
            summary.skipped += 1
            continue
        try:
            if action == "a":
                backend.decide(item, "accepted", None)
                summary.accepted += 1
            elif action == "r":
                note = ask("reason (optional)", "").strip() or None
                backend.decide(item, "rejected", note)
                summary.rejected += 1
            else:
                edit = _ask_edit(item, ask)
                note = ask("note (optional)", "").strip() or None
                new_uid = backend.edit(item, edit, note)
                console.print(f"stored revised requirement {new_uid}")
                summary.edited += 1
        except ReviewError as exc:
            console.print(f"[red]{exc}[/red] (left as proposed)")
            summary.errors.append(f"{item.uid}: {exc}")
    return summary
