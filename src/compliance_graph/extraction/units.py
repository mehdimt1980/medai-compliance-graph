"""Which pieces of a regulation the extractor runs on, with the context each one needs.

A unit is a paragraph (articles), an article without paragraphs, or the deepest annex section
(its points included). A section that has sub-sections contributes its own text as a separate
"own text" unit when that text states something; its sub-sections are units of their own.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from compliance_graph.graph.load import provision_uid
from compliance_graph.parsing.model import ParsedProvision, ParsedRegulationVersion, sha256_text
from compliance_graph.sources.registry import RegulationSpec

_MODAL = re.compile(r"\b(shall|should|may|must)\b", re.IGNORECASE)
_CONTEXT_TEXT_LIMIT = 600


@dataclass(frozen=True)
class ExtractionUnit:
    uid: str
    provision: ParsedProvision
    provision_uid: str
    path: str
    text: str  # every source_quote must be a substring of this
    context: str
    own_text_only: bool

    @property
    def text_sha256(self) -> str:
        return sha256_text(self.text)


def _describe(p: ParsedProvision) -> str:
    line = p.path + (f" — {p.heading}" if p.heading else "")
    if p.text and p.kind != "article":
        text = p.text if len(p.text) <= _CONTEXT_TEXT_LIMIT else p.text[:_CONTEXT_TEXT_LIMIT] + "…"
        line += f": {text}"
    return line


def _unit(
    p: ParsedProvision, ancestors: list[ParsedProvision], celex: str, *, own_only: bool = False
) -> ExtractionUnit:
    if own_only:
        lines = [p.text] + [
            f"{c.label or ''} {c.full_text}".strip() for c in p.children if c.kind != "section"
        ]
        text = "\n".join(line for line in lines if line)
    else:
        text = p.full_text
    context = "\n".join(_describe(a) for a in ancestors) or "(none)"
    if p.heading and not own_only:
        context += f"\nHeading of this provision: {p.heading}"
    uid = provision_uid(celex, p.canonical_id) + ("#own" if own_only else "")
    return ExtractionUnit(
        uid=uid,
        provision=p,
        provision_uid=provision_uid(celex, p.canonical_id),
        path=p.path + (" (introductory text)" if own_only else ""),
        text=text,
        context=context,
        own_text_only=own_only,
    )


def _units(
    p: ParsedProvision, ancestors: list[ParsedProvision], celex: str
) -> Iterator[ExtractionUnit]:
    below = [*ancestors, p]
    if p.kind == "article":
        paragraphs = [c for c in p.children if c.kind == "paragraph"]
        if not paragraphs:
            yield _unit(p, ancestors, celex)
            return
        if p.text and _MODAL.search(p.text):
            yield _unit(p, ancestors, celex, own_only=True)
        for c in paragraphs:
            yield _unit(c, below, celex)
    elif p.kind in {"annex", "chapter", "part"}:
        for c in p.children:
            yield from _units(c, below, celex)
    elif p.kind == "section" and any(c.kind == "section" for c in p.children):
        if _MODAL.search(p.text) or any(c.kind != "section" for c in p.children):
            yield _unit(p, ancestors, celex, own_only=True)
        for c in p.children:
            if c.kind == "section":
                yield from _units(c, below, celex)
    else:
        yield _unit(p, ancestors, celex)


def extraction_units(
    version: ParsedRegulationVersion, spec: RegulationSpec
) -> list[ExtractionUnit]:
    extractable = {item.element_id for item in spec.scope if item.extract}
    units: list[ExtractionUnit] = []
    for top in version.provisions:
        if top.canonical_id in extractable:
            units.extend(_units(top, [], version.celex))
    return units
