"""Planted-gap eval: compare the gap analysis with the answer key of the synthetic file.

Answer-key entries select requirements by regulation, the provision their quote is anchored
in (canonical id or a parent of it) and optionally a substring of the quoted legal text, so the
key is independent of extraction uids. Per entry type:

- gap:      detected when none of the matched requirements is *covered*
            (strict: all of them are *gap*, i.e. not even partial evidence was proposed)
- outdated: detected when at least one matched requirement is *outdated* and none is covered
            (evidence only in superseded document versions, or only in sections describing a
            model/dataset version that has since been replaced)
- covered:  correct when at least one matched requirement is *covered* (a miss here is a
            false gap)
- contradiction: detected when a CONTRADICTS link connects the two sections (any version)
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from compliance_graph.analysis.gaps import Contradiction, RequirementStatus

REGULATION_NAMES = {"ai_act": "AI Act", "mdr": "MDR"}


class KeyEntry(BaseModel):
    id: str
    regulation: Literal["ai_act", "mdr"]
    provision: str
    quote_contains: str | None = None
    why: str | None = None
    evidence: str | None = None


class ContradictionEntry(BaseModel):
    id: str
    a: str  # "DA-IP-001 §2"
    b: str
    why: str


class AnswerKey(BaseModel):
    description: str
    synthetic: bool
    product: str
    gaps: list[KeyEntry]
    outdated: list[KeyEntry]
    covered: list[KeyEntry]
    contradictions: list[ContradictionEntry]


class EntryResult(BaseModel):
    kind: Literal["gap", "outdated", "covered"]
    entry: KeyEntry
    matched: list[str]  # statuses of matched requirements
    correct: bool
    strict: bool


class ContradictionResult(BaseModel):
    entry: ContradictionEntry
    found: bool


class PlantedEval(BaseModel):
    entries: list[EntryResult]
    contradictions: list[ContradictionResult]
    unplanted_contradictions: list[Contradiction]
    unplanted_gaps: list[RequirementStatus]  # gap/outdated statuses no key entry explains
    unmatched_entries: list[str]


def load_answer_key(path: Path) -> AnswerKey:
    key = AnswerKey.model_validate(json.loads(path.read_text(encoding="utf-8")))
    if not key.synthetic:
        raise ValueError("The answer key must describe a synthetic technical file.")
    return key


def matches(entry: KeyEntry, status: RequirementStatus) -> bool:
    if status.regulation != REGULATION_NAMES[entry.regulation]:
        return False
    cid = status.canonical_id
    if cid != entry.provision and not cid.startswith(entry.provision + "."):
        return False
    return entry.quote_contains is None or (
        entry.quote_contains.casefold() in status.source_quote.casefold()
    )


def _section_ref(label: str) -> tuple[str, str]:
    """ "DA-IP-001 v1.0 §2" or "DA-IP-001 §2" -> ("DA-IP-001", "2")."""
    doc_key = label.split()[0]
    return doc_key, label.rsplit("§", 1)[-1].strip()


def evaluate(
    key: AnswerKey, statuses: list[RequirementStatus], found: list[Contradiction]
) -> PlantedEval:
    entries: list[EntryResult] = []
    unmatched: list[str] = []
    explained: set[str] = set()
    for kind, group in (("gap", key.gaps), ("outdated", key.outdated), ("covered", key.covered)):
        for entry in group:
            hits = [s for s in statuses if matches(entry, s)]
            if not hits:
                unmatched.append(entry.id)
                continue
            explained.update(s.uid for s in hits)
            kinds = [s.status for s in hits]
            if kind == "gap":
                correct = "covered" not in kinds
                strict = all(k == "gap" for k in kinds)
            elif kind == "outdated":
                correct = "outdated" in kinds and "covered" not in kinds
                strict = all(k == "outdated" for k in kinds)
            else:
                correct = "covered" in kinds
                strict = all(k == "covered" for k in kinds)
            entries.append(
                EntryResult(kind=kind, entry=entry, matched=kinds, correct=correct, strict=strict)
            )

    found_pairs = {frozenset({_section_ref(c.a_label), _section_ref(c.b_label)}): c for c in found}
    planted_pairs = set()
    results = []
    for x in key.contradictions:
        pair = frozenset({_section_ref(x.a), _section_ref(x.b)})
        planted_pairs.add(pair)
        results.append(ContradictionResult(entry=x, found=pair in found_pairs))
    unplanted_contradictions = [c for p, c in found_pairs.items() if p not in planted_pairs]
    unplanted_gaps = [
        s for s in statuses if s.status in {"gap", "outdated"} and s.uid not in explained
    ]
    return PlantedEval(
        entries=entries,
        contradictions=results,
        unplanted_contradictions=unplanted_contradictions,
        unplanted_gaps=unplanted_gaps,
        unmatched_entries=unmatched,
    )


class SectionInfo(BaseModel):
    id: str
    label: str
    heading: str
    doc_key: str
    text_sha256: str
    current: bool
    superseded_by: str | None
    stale: list[str] = []  # superseded model/dataset versions the section describes


def statuses_from_judgements(
    base: list[RequirementStatus],
    evidence_outcomes: dict[str, dict | None],
    candidate_sections: dict[str, list[str]],
    sections: dict[str, SectionInfo],
) -> list[RequirementStatus]:
    """Statuses from one judge's evidence run, without reading or writing graph evidence.

    ``evidence_outcomes`` maps requirement uid -> the judge's answer (``{"judgements": [...]}``)
    or None if it failed; ``candidate_sections`` maps uid -> section ids in label order (S1..).
    Links carry over to identical text in other versions of the same document, as in the
    stored path, so both judges are scored under the same rules.
    """
    from compliance_graph.analysis.gaps import EvidenceRef, classify

    out = []
    for s in base:
        answer = evidence_outcomes.get(s.uid)
        judged = answer is not None
        linked: dict[str, tuple[str, str | None]] = {}
        for j in (answer or {}).get("judgements", []):
            if j["verdict"] == "none":
                continue
            index = int(j["section"][1:]) - 1
            section_id = candidate_sections[s.uid][index]
            linked[section_id] = (j["verdict"], j.get("quote"))
            origin = sections[section_id]
            for other in sections.values():
                if (
                    other.id != origin.id
                    and other.doc_key == origin.doc_key
                    and other.text_sha256 == origin.text_sha256
                ):
                    linked.setdefault(other.id, (j["verdict"], j.get("quote")))
        evidence = [
            EvidenceRef(
                section=sid,
                label=sections[sid].label,
                heading=sections[sid].heading,
                strength=strength,
                quote=quote,
                rationale=None,
                status="proposed",
                current=sections[sid].current,
                superseded_by=sections[sid].superseded_by,
                stale=sections[sid].stale,
            )
            for sid, (strength, quote) in linked.items()
        ]
        out.append(
            s.model_copy(
                update={
                    "judged": judged,
                    "evidence": evidence,
                    "status": classify(judged, evidence, s.applicable),
                }
            )
        )
    return out


def _rate(results: list[EntryResult], kind: str, strict: bool = False) -> str:
    subset = [r for r in results if r.kind == kind]
    if not subset:
        return "–"
    ok = sum(r.strict if strict else r.correct for r in subset)
    return f"{ok}/{len(subset)}"


def render_planted_report(result: PlantedEval, models: list[str], git_rev: str) -> str:
    counts = Counter(s.status for s in result.unplanted_gaps)
    lines = [
        "# Planted-gap eval (synthetic Doku-Assistent technical file)",
        "",
        "> Research prototype, not legal or regulatory advice. The technical file and the answer "
        "key were written together by the project author (Claude); the evidence-linking and "
        "contradiction judgements were made by separate agents that did not see the key.",
        "",
        f"- Judged by: {', '.join(models) or 'n/a'}",
        f"- Code: `{git_rev}`",
        "",
        "## Results",
        "",
        "| Check | Detected | Strict |",
        "|---|---:|---:|",
        f"| Planted gaps found (no current full evidence) | {_rate(result.entries, 'gap')} | "
        f"{_rate(result.entries, 'gap', True)} |",
        f"| Outdated evidence found (superseded document, or replaced model/dataset) | "
        f"{_rate(result.entries, 'outdated')} | {_rate(result.entries, 'outdated', True)} |",
        f"| Documented controls covered (no false gap) | {_rate(result.entries, 'covered')} | "
        f"{_rate(result.entries, 'covered', True)} |",
        f"| Planted contradictions found | "
        f"{sum(c.found for c in result.contradictions)}/{len(result.contradictions)} | – |",
        "",
        "*Strict*: every requirement matched by the entry has exactly the expected status (for "
        "gaps: not even partial evidence was proposed).",
        "",
        f"Findings outside the answer key (not errors by definition; to inspect): "
        f"{len(result.unplanted_contradictions)} contradiction(s), {counts['gap']} gap and "
        f"{counts['outdated']} outdated requirement(s).",
        "",
        "## Per entry",
        "",
        "| Entry | Kind | Provision | Matched requirement statuses | Correct |",
        "|---|---|---|---|---|",
    ]
    for r in result.entries:
        provision = r.entry.provision + (
            f" “{r.entry.quote_contains}”" if r.entry.quote_contains else ""
        )
        lines.append(
            f"| {r.entry.id} | {r.kind} | {REGULATION_NAMES[r.entry.regulation]} {provision} | "
            f"{', '.join(r.matched)} | {'yes' if r.correct else '**no**'} |"
        )
    for c in result.contradictions:
        lines.append(
            f"| {c.entry.id} | contradiction | {c.entry.a} vs {c.entry.b} | – | "
            f"{'yes' if c.found else '**no**'} |"
        )
    if result.unmatched_entries:
        lines += [
            "",
            "Answer-key entries that matched no extracted requirement (extraction did not "
            f"produce a requirement for them): {', '.join(result.unmatched_entries)}.",
        ]
    if result.unplanted_contradictions:
        lines += ["", "## Contradictions outside the answer key", ""]
        for c in result.unplanted_contradictions:
            lines.append(f"- {c.a_label} vs {c.b_label}: {c.rationale}")
    if result.unplanted_gaps:
        lines += ["", "## Gaps and outdated findings outside the answer key", ""]
        for s in result.unplanted_gaps:
            lines.append(f"- {s.status}: {s.regulation} {s.quoted_path} — {s.statement}")
    return "\n".join(lines) + "\n"
