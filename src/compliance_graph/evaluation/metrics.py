"""Extraction metrics against the gold set.

Two matchers are reported. *Semantic* (the headline) matches statements by embedding
similarity at the calibrated threshold. *Quote overlap* matches requirements whose verbatim
quote spans overlap with IoU >= 0.5; it is deterministic and independent of wording, and is
reported as a robustness check because statement embeddings separate same-provision
requirements poorly (see the calibration notes in evals/gold/README.md).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from compliance_graph.evaluation.embeddings import Embedder
from compliance_graph.evaluation.gold import GoldProvision
from compliance_graph.evaluation.matching import Match, match_pairs, similarity_matrix
from compliance_graph.extraction.extractor import ExtractionRunRecord, UnitOutcome
from compliance_graph.extraction.quotes import is_verbatim, locate
from compliance_graph.parsing.model import ParsedRegulationVersion


class MatchedPair(BaseModel):
    gold: int
    pred: int
    score: float
    actor_ok: bool
    actor_explicit_ok: bool
    modality_ok: bool
    quote_iou: float


class ProvisionResult(BaseModel):
    regulation: str
    canonical_id: str
    path: str
    gold_statements: list[str]
    pred_statements: list[str]
    best_scores_gold: list[float]  # best similarity of each gold to any prediction
    best_scores_pred: list[float]
    matches: list[MatchedPair]  # semantic matcher
    quote_matches: list[MatchedPair]  # quote-overlap matcher
    n_pred_quotes_verbatim: int
    first_attempt_quotes: int
    first_attempt_verbatim: int
    attempts: int
    failed: bool

    @property
    def n_gold(self) -> int:
        return len(self.gold_statements)

    @property
    def n_pred(self) -> int:
        return len(self.pred_statements)


class Totals(BaseModel):
    provisions: int
    gold: int
    pred: int
    matched: int
    precision: float
    recall: float
    f1: float
    actor_accuracy: float | None
    actor_explicit_accuracy: float | None
    modality_accuracy: float | None
    mean_quote_iou: float | None
    first_attempt_verbatim: float | None
    final_verbatim: float | None
    failed_units: int


def _span_iou(a: tuple[int, int] | None, b: tuple[int, int] | None) -> float:
    if a is None or b is None:
        return 0.0
    overlap = max(0, min(a[1], b[1]) - max(a[0], b[0]))
    union = max(a[1], b[1]) - min(a[0], b[0])
    return overlap / union if union else 0.0


QUOTE_IOU_THRESHOLD = 0.5
Matcher = Literal["semantic", "quote"]


def _ratio(num: int, den: int) -> float | None:
    return num / den if den else None


def _find_outcome(record: ExtractionRunRecord, provision_uid: str) -> UnitOutcome | None:
    for unit in record.units:
        if unit.unit_uid == provision_uid:  # whole-provision unit, not "#own"
            return unit
    return None


def evaluate_provision(
    gold: GoldProvision,
    version: ParsedRegulationVersion,
    record: ExtractionRunRecord,
    embedder: Embedder,
    threshold: float,
) -> ProvisionResult:
    provision = version.find(gold.canonical_id)
    text = provision.full_text
    outcome = _find_outcome(record, f"{version.celex}/{gold.canonical_id}")
    if outcome is None:
        raise ValueError(f"{gold.path} was not extracted in run {record.run_id}")
    preds = outcome.requirements
    scores = similarity_matrix(
        [g.statement for g in gold.requirements], [p.statement for p in preds], embedder
    )
    gold_spans = [locate(g.source_quote, text) for g in gold.requirements]
    pred_spans = [(p.quote_start, p.quote_end) for p in preds]
    overlaps = [[_span_iou(gs, ps) for ps in pred_spans] for gs in gold_spans]

    def pairs(found: list[Match]) -> list[MatchedPair]:
        out = []
        for m in found:
            g, p = gold.requirements[m.gold], preds[m.pred]
            out.append(
                MatchedPair(
                    gold=m.gold,
                    pred=m.pred,
                    score=m.score,
                    actor_ok=g.actor == p.actor,
                    actor_explicit_ok=g.actor_explicit == p.actor_explicit,
                    modality_ok=g.modality == p.modality,
                    quote_iou=overlaps[m.gold][m.pred],
                )
            )
        return out

    return ProvisionResult(
        regulation=gold.regulation,
        canonical_id=gold.canonical_id,
        path=gold.path,
        gold_statements=[g.statement for g in gold.requirements],
        pred_statements=[p.statement for p in preds],
        best_scores_gold=[max(row, default=0.0) for row in scores],
        best_scores_pred=[
            max((scores[gi][pi] for gi in range(len(scores))), default=0.0)
            for pi in range(len(preds))
        ],
        matches=pairs(match_pairs(scores, threshold)),
        quote_matches=pairs(match_pairs(overlaps, QUOTE_IOU_THRESHOLD)),
        n_pred_quotes_verbatim=sum(1 for p in preds if is_verbatim(p.source_quote, text)),
        first_attempt_quotes=outcome.first_attempt_quotes,
        first_attempt_verbatim=outcome.first_attempt_verbatim,
        attempts=outcome.attempts,
        failed=outcome.error is not None,
    )


def totals(results: list[ProvisionResult], matcher: Matcher = "semantic") -> Totals:
    gold = sum(r.n_gold for r in results)
    pred = sum(r.n_pred for r in results)
    matches = [
        m for r in results for m in (r.matches if matcher == "semantic" else r.quote_matches)
    ]
    matched = len(matches)
    precision = matched / pred if pred else 0.0
    recall = matched / gold if gold else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    first_quotes = sum(r.first_attempt_quotes for r in results)
    return Totals(
        provisions=len(results),
        gold=gold,
        pred=pred,
        matched=matched,
        precision=precision,
        recall=recall,
        f1=f1,
        actor_accuracy=_ratio(sum(m.actor_ok for m in matches), matched),
        actor_explicit_accuracy=_ratio(sum(m.actor_explicit_ok for m in matches), matched),
        modality_accuracy=_ratio(sum(m.modality_ok for m in matches), matched),
        mean_quote_iou=sum(m.quote_iou for m in matches) / matched if matched else None,
        first_attempt_verbatim=_ratio(sum(r.first_attempt_verbatim for r in results), first_quotes),
        final_verbatim=_ratio(sum(r.n_pred_quotes_verbatim for r in results), pred),
        failed_units=sum(r.failed for r in results),
    )
