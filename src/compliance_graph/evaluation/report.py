"""Markdown report for the extraction eval."""

from __future__ import annotations

from compliance_graph.evaluation.gold import GoldSet
from compliance_graph.evaluation.matching import Calibration
from compliance_graph.evaluation.metrics import ProvisionResult, Totals, totals
from compliance_graph.extraction.extractor import ExtractionRunRecord

REGULATION_NAMES = {"ai_act": "AI Act", "mdr": "MDR"}


def _pct(value: float | None) -> str:
    return "–" if value is None else f"{100 * value:.1f}%"


def _row(label: str, t: Totals) -> str:
    return (
        f"| {label} | {t.provisions} | {t.gold} | {t.pred} | {t.matched} | {_pct(t.precision)} | "
        f"{_pct(t.recall)} | {_pct(t.f1)} | {_pct(t.actor_accuracy)} | "
        f"{_pct(t.actor_explicit_accuracy)} | {_pct(t.modality_accuracy)} | "
        f"{'–' if t.mean_quote_iou is None else f'{t.mean_quote_iou:.2f}'} | "
        f"{_pct(t.first_attempt_verbatim)} | {_pct(t.final_verbatim)} | {t.failed_units} |"
    )


def _same_family(model: str, annotator: str) -> bool:
    """True when the extracting model and the gold annotator are both Claude models."""
    return model.lower().startswith("claude") and "claude" in annotator.lower()


def _short(text: str, limit: int = 110) -> str:
    text = text.replace("|", "\\|")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def render_report(
    results: list[ProvisionResult],
    records: list[ExtractionRunRecord],
    gold: GoldSet,
    calibration: Calibration,
    git_rev: str,
) -> str:
    lines = [
        "# Requirement extraction eval",
        "",
        "> Research prototype, not legal or regulatory advice. Gold requirements are one "
        "annotator's reading of the provisions.",
        "",
        "## Setup",
        "",
    ]
    for r in records:
        lines.append(
            f"- **{REGULATION_NAMES.get(r.regulation_key, r.regulation_key)}**: run "
            f"`{r.run_id}`, {r.provider}:`{r.model}`, prompt `{r.prompt_version}` "
            f"(`{r.prompt_sha}`), text `{r.celex}`, code `{r.git_rev}`"
        )
    lines += [
        f"- Gold set: version {gold.version}, status **{gold.status}**, annotator: "
        f"{gold.annotator}" + (f", reviewed by {gold.reviewed_by}" if gold.reviewed_by else ""),
        f"- Matching: `{calibration.embedding_model}` cosine similarity, optimal one-to-one "
        f"assignment per provision, threshold **τ = {calibration.threshold:.3f}** (chosen on "
        f"{calibration.n_positive} positive / {calibration.n_negative} negative hand-labelled "
        f"pairs: F1 {calibration.f1:.2f}; lowest positive {calibration.min_positive_score:.3f},"
        f" highest negative {calibration.max_negative_score:.3f})",
        f"- Report generated at code `{git_rev}`",
        "",
    ]
    if any(_same_family(r.model, gold.annotator) for r in records):
        lines += [
            "> **Independence caveat.** The predictions come from the same model family that "
            "drafted the gold set (Claude), following the same written guidelines. The "
            "extracting agents never saw the gold set, but shared conventions make agreement "
            "(especially on statement wording, which the semantic matcher scores) higher than "
            "an independent model or annotator would reach. Read these numbers as a check of "
            "the pipeline and of guideline consistency, not as an independent accuracy "
            "estimate.",
            "",
        ]
    lines += [
        "## Results",
        "",
        "| Regulation | Provisions | Gold | Predicted | Matched | Precision | Recall | F1 | "
        "Actor acc. | Actor-explicit acc. | Modality acc. | Quote IoU | Verbatim (1st try) | "
        "Verbatim (final) | Failed |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key, name in REGULATION_NAMES.items():
        subset = [r for r in results if r.regulation == key]
        if subset:
            lines.append(_row(name, totals(subset)))
    lines.append(_row("**All**", totals(results)))
    lines += [
        "",
        "**Robustness check: quote-overlap matching** (a prediction matches a gold requirement "
        "when their verbatim quote spans overlap with IoU >= 0.5; same one-to-one assignment):",
        "",
        "| Regulation | Provisions | Gold | Predicted | Matched | Precision | Recall | F1 | "
        "Actor acc. | Actor-explicit acc. | Modality acc. | Quote IoU | Verbatim (1st try) | "
        "Verbatim (final) | Failed |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key, name in REGULATION_NAMES.items():
        subset = [r for r in results if r.regulation == key]
        if subset:
            lines.append(_row(name, totals(subset, "quote")))
    lines.append(_row("**All**", totals(results, "quote")))
    lines += [
        "",
        "Precision and recall count requirements matched one-to-one. Actor, "
        "actor-explicit and modality accuracy, and quote IoU (character overlap of the "
        "predicted and gold quote spans) are measured on matched pairs only. *Verbatim (1st "
        "try)* is the share of quotes in the model's first answer that occur verbatim in the "
        "provision; non-verbatim answers are retried with the error, so *final* is 100% by "
        "construction unless a unit failed.",
        "",
        "## Per provision",
        "",
        "| Provision | Gold | Pred | Matched (semantic) | Matched (quote) | Actor | Modality | "
        "Calls |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        actor = sum(m.actor_ok for m in r.matches)
        modality = sum(m.modality_ok for m in r.matches)
        failed = " (failed)" if r.failed else ""
        lines.append(
            f"| {REGULATION_NAMES[r.regulation]} {r.path}{failed} | {r.n_gold} | {r.n_pred} | "
            f"{len(r.matches)} | {len(r.quote_matches)} | {actor}/{len(r.matches)} | "
            f"{modality}/{len(r.matches)} | {r.attempts} |"
        )
    lines += ["", "## Errors (semantic matcher)", ""]
    any_error = False
    for r in results:
        matched_gold = {m.gold for m in r.matches}
        matched_pred = {m.pred for m in r.matches}
        missed = [i for i in range(r.n_gold) if i not in matched_gold]
        extra = [i for i in range(r.n_pred) if i not in matched_pred]
        wrong = [m for m in r.matches if not (m.actor_ok and m.modality_ok)]
        if not (missed or extra or wrong):
            continue
        any_error = True
        lines.append(f"**{REGULATION_NAMES[r.regulation]} {r.path}**")
        lines.append("")
        for i in missed:
            lines.append(
                f"- missed (best sim {r.best_scores_gold[i]:.3f}): {_short(r.gold_statements[i])}"
            )
        for i in extra:
            lines.append(
                f"- unmatched prediction (best sim {r.best_scores_pred[i]:.3f}): "
                f"{_short(r.pred_statements[i])}"
            )
        for m in wrong:
            lines.append(
                f"- attribute mismatch: {_short(r.gold_statements[m.gold], 80)} "
                f"(actor ok: {m.actor_ok}, modality ok: {m.modality_ok})"
            )
        lines.append("")
    if not any_error:
        lines.append("None.")
    return "\n".join(lines) + "\n"
