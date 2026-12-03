"""One-to-one matching of predicted to gold requirements, and threshold calibration.

Matching is done per provision: all gold x predicted statement pairs are scored by cosine
similarity of their embeddings; pairs below the threshold are ineligible; among the eligible
pairs an optimal one-to-one assignment (Hungarian algorithm) maximises the total similarity.
Greedy highest-first matching was rejected because it can block a second valid match and so
under-count recall. The threshold is chosen on hand-labelled pairs (``calibrate``), never on
the eval set.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from compliance_graph.evaluation.embeddings import Embedder, cosine

THRESHOLD_FILE = "matching_threshold.json"


@dataclass(frozen=True)
class Match:
    gold: int
    pred: int
    score: float


def similarity_matrix(gold: list[str], pred: list[str], embedder: Embedder) -> list[list[float]]:
    if not gold or not pred:
        return [[0.0] * len(pred) for _ in gold]
    vectors = embedder.embed(gold + pred)
    g, p = vectors[: len(gold)], vectors[len(gold) :]
    return [[cosine(a, b) for b in p] for a in g]


def match_pairs(scores: list[list[float]], threshold: float) -> list[Match]:
    """Optimal one-to-one assignment over pairs with similarity >= ``threshold``."""
    if not scores or not scores[0]:
        return []
    from scipy.optimize import linear_sum_assignment

    weights = [[s if s >= threshold else 0.0 for s in row] for row in scores]
    rows, cols = linear_sum_assignment(weights, maximize=True)
    matches = [
        Match(gold=int(g), pred=int(p), score=scores[g][p])
        for g, p in zip(rows, cols, strict=True)
        if scores[g][p] >= threshold
    ]
    return sorted(matches, key=lambda m: m.gold)


class CalibrationPair(BaseModel):
    a: str
    b: str
    same: bool


class Calibration(BaseModel):
    embedding_model: str
    threshold: float
    f1: float
    precision: float
    recall: float
    n_positive: int
    n_negative: int
    min_positive_score: float
    max_negative_score: float
    computed_at: datetime
    method: str = (
        "threshold on cosine similarity maximising F1 over hand-labelled pairs; ties broken "
        "towards the stricter (higher) threshold; grid 0.700-0.995 step 0.005"
    )


def load_pairs(gold_dir: Path) -> list[CalibrationPair]:
    data = json.loads((gold_dir / "matching_calibration.json").read_text(encoding="utf-8"))
    return [CalibrationPair.model_validate(p) for p in data["pairs"]]


def calibrate(pairs: list[CalibrationPair], embedder: Embedder) -> Calibration:
    vectors = embedder.embed([t for p in pairs for t in (p.a, p.b)])
    scores = [cosine(vectors[2 * i], vectors[2 * i + 1]) for i in range(len(pairs))]
    best: tuple[float, float, float, float] | None = None  # (f1, t, precision, recall)
    for step in range(60):
        t = round(0.700 + step * 0.005, 3)
        tp = sum(1 for p, s in zip(pairs, scores, strict=True) if p.same and s >= t)
        fp = sum(1 for p, s in zip(pairs, scores, strict=True) if not p.same and s >= t)
        fn = sum(1 for p, s in zip(pairs, scores, strict=True) if p.same and s < t)
        precision = tp / (tp + fp) if tp + fp else 1.0
        recall = tp / (tp + fn) if tp + fn else 1.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        if best is None or f1 >= best[0]:
            best = (f1, t, precision, recall)
    assert best is not None
    pos = [s for p, s in zip(pairs, scores, strict=True) if p.same]
    neg = [s for p, s in zip(pairs, scores, strict=True) if not p.same]
    return Calibration(
        embedding_model=embedder.name,
        threshold=best[1],
        f1=best[0],
        precision=best[2],
        recall=best[3],
        n_positive=len(pos),
        n_negative=len(neg),
        min_positive_score=min(pos),
        max_negative_score=max(neg),
        computed_at=datetime.now(UTC),
    )


def save_calibration(calibration: Calibration, gold_dir: Path) -> Path:
    path = gold_dir / THRESHOLD_FILE
    path.write_text(calibration.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


def load_calibration(gold_dir: Path) -> Calibration:
    path = gold_dir / THRESHOLD_FILE
    if not path.exists():
        raise FileNotFoundError("No matching threshold yet: run `cgraph calibrate-matcher`.")
    return Calibration.model_validate_json(path.read_text(encoding="utf-8"))
