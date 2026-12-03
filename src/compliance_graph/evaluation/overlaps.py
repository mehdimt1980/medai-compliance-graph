"""Overlap-mapping eval against hand-written gold pairs (keyed on legal-text anchors)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from compliance_graph.evidence.overlaps import OverlapPair, RequirementRef

OVERLAP_RELATIONS = {"equivalent", "overlapping"}


class Anchor(BaseModel):
    provision: str
    quote_contains: str | None = None

    def matches(self, ref: RequirementRef) -> bool:
        cid = ref.canonical_id
        if cid != self.provision and not cid.startswith(self.provision + "."):
            return False
        return self.quote_contains is None or (
            self.quote_contains.casefold() in ref.quote.casefold()
        )


class GoldPair(BaseModel):
    id: str
    expected: Literal["overlap", "no_overlap"]
    ai: Anchor
    mdr: list[Anchor]
    why: str


class OverlapGold(BaseModel):
    description: str
    status: str
    pairs: list[GoldPair]


class PairResult(BaseModel):
    id: str
    expected: str
    retrieved: bool  # the pair was among the judged candidates
    relations: list[str]  # judged relations of matching candidate pairs
    predicted: Literal["overlap", "no_overlap"]
    correct: bool


def load_gold(path: Path) -> OverlapGold:
    return OverlapGold.model_validate(json.loads(path.read_text(encoding="utf-8")))


def evaluate(
    gold: OverlapGold, pairs: list[OverlapPair], relations: dict[str, str]
) -> list[PairResult]:
    """``relations``: judged relation per pair key; pairs never retrieved count as none."""
    results = []
    for g in gold.pairs:
        hits = [p for p in pairs if g.ai.matches(p.ai) and any(m.matches(p.mdr) for m in g.mdr)]
        judged = [relations[p.key] for p in hits if p.key in relations]
        predicted: Literal["overlap", "no_overlap"] = (
            "overlap" if any(r in OVERLAP_RELATIONS for r in judged) else "no_overlap"
        )
        results.append(
            PairResult(
                id=g.id,
                expected=g.expected,
                retrieved=bool(hits),
                relations=judged,
                predicted=predicted,
                correct=predicted == g.expected,
            )
        )
    return results


def render(results: list[PairResult], models: list[str], git_rev: str) -> str:
    pos = [r for r in results if r.expected == "overlap"]
    neg = [r for r in results if r.expected == "no_overlap"]
    tp = sum(r.predicted == "overlap" for r in pos)
    fp = sum(r.predicted == "overlap" for r in neg)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / len(pos) if pos else 0.0
    lines = [
        "# AI Act ↔ MDR overlap eval",
        "",
        "> Research prototype, not legal advice. Gold pairs drafted by Claude; judgements by "
        "separate agents that did not see them.",
        "",
        f"- Judged by: {', '.join(models) or 'n/a'}",
        f"- Code: `{git_rev}`",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Gold overlap pairs retrieved as candidates | "
        f"{sum(r.retrieved for r in pos)}/{len(pos)} |",
        f"| Overlap pairs found (recall) | {tp}/{len(pos)} ({recall:.0%}) |",
        f"| Non-overlap pairs judged as overlap (false positives) | {fp}/{len(neg)} |",
        f"| Precision on gold pairs | {precision:.0%} |",
        f"| Gold non-overlap pairs that reached the judge | "
        f"{sum(r.retrieved for r in neg)}/{len(neg)} |",
        "",
        "A gold pair that was never retrieved counts as *no overlap*: for overlap pairs that is "
        "a miss, for non-overlap pairs it is correct without the judge being tested. Only "
        "retrieved pairs test the judgement.",
        "",
        "| Pair | Expected | Retrieved | Judged relations | Correct |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(
            f"| {r.id} | {r.expected} | {'yes' if r.retrieved else 'no'} | "
            f"{', '.join(r.relations) or '–'} | {'yes' if r.correct else '**no**'} |"
        )
    return "\n".join(lines) + "\n"
