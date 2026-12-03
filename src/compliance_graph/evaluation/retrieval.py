"""Retrieval eval: do paraphrased questions find the right requirement or section?

Compares the plain full-text provision search the agent had before (``search_provisions``)
with ``semantic_search`` in its three modes (full text only, vector only, hybrid). Each method
gets the question as typed; the rank of the first hit that matches a target is recorded.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

LIMIT = 10


class Target(BaseModel):
    kind: Literal["requirement", "section"]
    regulation: Literal["AI Act", "MDR"] | None = None
    provision: str | None = None  # canonical id; matches it and everything under it
    section: str | None = None  # "DA-ARC-001#2"; matches that section in any version


class Question(BaseModel):
    id: str
    query: str
    targets: list[Target]

    @property
    def kind(self) -> str:
        return self.targets[0].kind


class Method(BaseModel):
    name: str
    description: str


class QuestionResult(BaseModel):
    question_id: str
    method: str
    rank: int | None  # 1-based rank of the first matching hit within LIMIT, else None
    top: list[str]  # first three hits, for the report


def load_questions(path: Path) -> list[Question]:
    data = json.loads(path.read_text(encoding="utf-8"))
    questions = [Question.model_validate(q) for q in data["questions"]]
    for q in questions:
        if len({t.kind for t in q.targets}) != 1:
            raise ValueError(f"{q.id}: all targets of a question must be of one kind")
    return questions


def _under(cid: str, prefix: str) -> bool:
    return cid == prefix or cid.startswith(prefix + ".")


def matches(target: Target, row: dict) -> bool:
    """``row`` is a semantic_search row (``kind`` set) or a search_provisions row (no kind)."""
    kind = row.get("kind", "provision")
    if target.kind == "section":
        if kind != "section":
            return False
        doc_key, number = row["id"].split("@", 1)[0], row["id"].rsplit("#", 1)[-1]
        return f"{doc_key}#{number}" == target.section
    if kind not in ("requirement", "provision") or row.get("regulation") != target.regulation:
        return False
    cid = row["canonical_id"] if kind == "requirement" else row["id"].split("/", 1)[1]
    return _under(cid, target.provision or "")


def first_rank(question: Question, rows: list[dict]) -> int | None:
    for rank, row in enumerate(rows, start=1):
        if any(matches(t, row) for t in question.targets):
            return rank
    return None


def _label(row: dict) -> str:
    kind = row.get("kind", "provision")
    if kind == "section":
        return f"{row['id']} {row.get('heading', '')}".strip()
    return f"{row.get('regulation')} {row.get('provision') or row.get('path')}"


Search = Callable[[str, dict], list[dict]]  # (tool name, arguments) -> rows

METHODS = [
    Method(name="search_provisions", description="full text over provision texts (before)"),
    Method(name="fulltext", description="semantic_search, full text only"),
    Method(name="vector", description="semantic_search, embeddings only"),
    Method(name="hybrid", description="semantic_search, embeddings + full text (RRF)"),
]


def run(questions: list[Question], search: Search) -> list[QuestionResult]:
    results = []
    for q in questions:
        for method in METHODS:
            if method.name == "search_provisions":
                if q.kind != "requirement":
                    continue  # provision search cannot return technical-file sections
                rows = search("search_provisions", {"query": q.query, "limit": LIMIT})
            else:
                scope = "requirements" if q.kind == "requirement" else "sections"
                rows = search(
                    "semantic_search",
                    {"query": q.query, "limit": LIMIT, "scope": scope, "mode": method.name},
                )
            results.append(
                QuestionResult(
                    question_id=q.id,
                    method=method.name,
                    rank=first_rank(q, rows),
                    top=[_label(r) for r in rows[:3]],
                )
            )
    return results


class Summary(BaseModel):
    method: str
    kind: str
    n: int
    hit1: int
    hit3: int
    hit5: int
    hit10: int
    mrr: float


def summarise(questions: list[Question], results: list[QuestionResult]) -> list[Summary]:
    kind_of = {q.id: q.kind for q in questions}
    out = []
    for method in METHODS:
        for kind in ("requirement", "section"):
            ranks = [
                r.rank
                for r in results
                if r.method == method.name and kind_of[r.question_id] == kind
            ]
            if not ranks:
                continue
            out.append(
                Summary(
                    method=method.name,
                    kind=kind,
                    n=len(ranks),
                    hit1=sum(r is not None and r <= 1 for r in ranks),
                    hit3=sum(r is not None and r <= 3 for r in ranks),
                    hit5=sum(r is not None and r <= 5 for r in ranks),
                    hit10=sum(r is not None for r in ranks),
                    mrr=round(sum(1 / r for r in ranks if r) / len(ranks), 3),
                )
            )
    return out


def render(
    questions: list[Question], results: list[QuestionResult], embedding_model: str, git_rev: str
) -> str:
    described = {m.name: m.description for m in METHODS}
    lines = [
        "# Retrieval eval (semantic_search vs full-text provision search)",
        "",
        "> Research prototype, not legal or regulatory advice. The questions and targets were "
        "written by the project author (Claude), who also built the tool and knows the graph; "
        "they were fixed before this eval was run, but they are not an independent benchmark. "
        f"{len(questions)} questions is a smoke test, not a statistically strong comparison.",
        "",
        f"- Embedding model: `{embedding_model}`",
        f"- Code: `{git_rev}`",
        f"- Each method returns at most {LIMIT} hits; rank = position of the first hit that "
        "matches a target (requirement quoting the target provision or a provision under it; "
        "the target section in any document version).",
        "",
        "## Summary",
        "",
        "| Method | Targets | n | hit@1 | hit@3 | hit@5 | hit@10 | MRR |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for s in summarise(questions, results):
        lines.append(
            f"| {s.method} ({described[s.method]}) | {s.kind}s | {s.n} | {s.hit1} | {s.hit3} | "
            f"{s.hit5} | {s.hit10} | {s.mrr:.3f} |"
        )
    lines += [
        "",
        "`search_provisions` returns provisions, so for requirement targets it counts as a hit "
        "when the provision is the target or lies under it; it cannot return technical-file "
        "sections and is not run on section questions.",
        "",
        f"## Per question (rank of the first matching hit; – = not in the top {LIMIT})",
        "",
        "| Id | Question | Target | " + " | ".join(m.name for m in METHODS) + " |",
        "|---|---|---|" + "---:|" * len(METHODS),
    ]
    by_key = {(r.question_id, r.method): r for r in results}
    for q in questions:
        target = ", ".join(
            f"{t.regulation} {t.provision}" if t.kind == "requirement" else str(t.section)
            for t in q.targets
        )
        cells = []
        for m in METHODS:
            r = by_key.get((q.id, m.name))
            cells.append("n/a" if r is None else (str(r.rank) if r.rank else "–"))
        lines.append(f"| {q.id} | {q.query} | {target} | " + " | ".join(cells) + " |")
    lines += ["", "## Top three hits of the hybrid method", ""]
    for q in questions:
        r = by_key[(q.id, "hybrid")]
        lines.append(f"- {q.id}: " + "; ".join(r.top))
    return "\n".join(lines) + "\n"
