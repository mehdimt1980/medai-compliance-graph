"""Curated application dates, verified against the stored legal text.

Dates of application are legal facts, so they are never typed in from memory: each rule
cites the provision of a specific text version that states it and quotes it verbatim, and
the date must appear in that quote. Which provisions a rule covers is expressed with the
official division ids of the source (e.g. ``cpt_III.sct_2``), not with article lists.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from compliance_graph.parsing.model import ParsedRegulationVersion


class ApplicationRule(BaseModel):
    id: str
    regulation: Literal["ai_act", "mdr"]
    version: str  # CELEX of the text version that states the rule
    provision: str  # canonical id of the provision stating the date
    quote: str
    applies_from: date
    condition: str
    condition_key: str  # e.g. "art_6_1": high-risk under Article 6(1); "general"
    divisions: list[str]  # official division ids covered; empty = whole act
    scope_provision: str | None = None  # where the covered divisions are named, if elsewhere
    scope_quote: str | None = None
    except_provisions: list[str] = []
    note: str | None = None


class RuleSet(BaseModel):
    description: str
    method: Literal["human-curated"]
    rules: list[ApplicationRule]


def load_rules(path: Path) -> RuleSet:
    return RuleSet.model_validate(json.loads(path.read_text(encoding="utf-8")))


def date_in_words(day: date) -> str:
    return f"{day.day} {day:%B} {day.year}"


def verify_rules(rules: RuleSet, versions: dict[str, ParsedRegulationVersion]) -> list[str]:
    """Problems: quotes that are not verbatim, dates not stated in the quote, unknown refs."""
    problems = []
    for rule in rules.rules:
        version = versions.get(rule.version)
        if version is None:
            problems.append(f"{rule.id}: text version {rule.version} is not processed")
            continue
        try:
            text = version.find(rule.provision).full_text
        except KeyError:
            problems.append(f"{rule.id}: {rule.provision} not in {rule.version}")
            continue
        if rule.quote not in text:
            problems.append(f"{rule.id}: quote is not verbatim in {rule.provision}")
        if date_in_words(rule.applies_from) not in rule.quote:
            problems.append(f"{rule.id}: {rule.applies_from} is not stated in the quote")
        if rule.scope_provision is not None:
            try:
                scope_text = version.find(rule.scope_provision).full_text
            except KeyError:
                problems.append(f"{rule.id}: {rule.scope_provision} not in {rule.version}")
            else:
                if not rule.scope_quote or rule.scope_quote not in scope_text:
                    problems.append(f"{rule.id}: scope quote is not verbatim")
        known = {p.division for p in version.walk() if p.division}
        unknown = [d for d in rule.divisions if d not in known]
        if unknown:
            problems.append(f"{rule.id}: divisions {unknown} contain no ingested article")
    return problems


def rule_in_force(rules: RuleSet, version_celex: str, condition_key: str) -> ApplicationRule | None:
    matches = [
        r for r in rules.rules if r.version == version_celex and r.condition_key == condition_key
    ]
    if len(matches) > 1:
        raise ValueError(f"Ambiguous rules for {version_celex}/{condition_key}")
    return matches[0] if matches else None


def covers(rule: ApplicationRule, canonical_id: str, division: str | None) -> bool:
    if any(canonical_id == e or canonical_id.startswith(e + ".") for e in rule.except_provisions):
        return False
    return not rule.divisions or division in rule.divisions
