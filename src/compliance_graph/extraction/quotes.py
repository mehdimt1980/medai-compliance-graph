"""Deterministic grounding checks: every quote must occur verbatim in the provision text."""

from __future__ import annotations

from compliance_graph.extraction.schema import ExtractionResult, requirement_uid
from compliance_graph.parsing.model import ParsedProvision
from compliance_graph.parsing.text import normalize

_TYPOGRAPHIC = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def is_verbatim(quote: str, text: str) -> bool:
    return bool(quote.strip()) and quote in text


def locate(quote: str, text: str) -> tuple[int, int] | None:
    start = text.find(quote)
    return (start, start + len(quote)) if start >= 0 and quote else None


def _near_miss_hint(quote: str, text: str) -> str:
    if normalize(quote) in normalize(text):
        return " It only matches after collapsing whitespace: copy the spacing exactly."
    if normalize(quote).casefold() in normalize(text).casefold():
        return " It only matches ignoring case: copy the capitalisation exactly."
    if normalize(quote).translate(_TYPOGRAPHIC) in normalize(text).translate(_TYPOGRAPHIC):
        return " It only matches after replacing typographic quotes/dashes: copy them exactly."
    if "..." in quote or "…" in quote:
        return " Do not shorten quotes with ellipses; quote one contiguous span."
    return ""


def quote_problems(result: ExtractionResult, text: str, unit_uid: str) -> list[str]:
    problems: list[str] = []
    seen: dict[str, int] = {}
    for i, req in enumerate(result.requirements):
        if not is_verbatim(req.source_quote, text):
            problems.append(
                f"requirements[{i}].source_quote is not a verbatim substring of the provision "
                f"text: {req.source_quote[:160]!r}.{_near_miss_hint(req.source_quote, text)}"
            )
        uid = requirement_uid(unit_uid, req.source_quote, req.actor, req.modality)
        if uid in seen:
            problems.append(
                f"requirements[{i}] and requirements[{seen[uid]}] use the same source_quote, "
                "actor and modality; merge them or quote the span specific to each."
            )
        seen.setdefault(uid, i)
    return problems


def narrowest_provision(quote: str, provision: ParsedProvision) -> ParsedProvision:
    """The deepest provision (point, sub-section, ...) whose text contains the whole quote."""
    for child in provision.children:
        if quote in child.full_text:
            return narrowest_provision(quote, child)
    return provision
