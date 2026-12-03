"""Parsed regulation as stored in ``data/processed/<celex>.json`` (graph rebuilds from this)."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ProvisionKind = Literal[
    "article",
    "paragraph",
    "point",
    "subpoint",
    "indent",
    "annex",
    "chapter",  # "CHAPTER I" of an annex
    "part",  # "Section A" of an annex (a lettered grouping, not a numbered section)
    "section",
]


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class AmendmentMarker(BaseModel):
    """A ▼M marker from the consolidated text: which act inserted/replaced this content."""

    celex: str
    action: str | None = None  # e.g. "INSERTED", "REPLACED"; None for the base act

    def as_str(self) -> str:
        return f"{self.celex}:{self.action}" if self.action else self.celex


class ParsedProvision(BaseModel):
    canonical_id: str  # e.g. "art_9.par_2.pt_a", "anx_I.sec_17.1"
    path: str  # citation label, e.g. "Art. 9(2)(a)", "Annex I §17.1"
    kind: ProvisionKind
    label: str | None = None  # as printed: "2.", "(a)", "17.1."
    heading: str | None = None
    text: str = ""  # own text (without children), paragraphs joined by "\n"
    full_text: str = ""  # own text and children's labelled text, in document order
    text_sha256: str = ""
    amendment_markers: list[AmendmentMarker] = Field(default_factory=list)
    partial: bool = False  # True when some children were left out of scope
    # Official structural unit enclosing an article, from the ELI ids of the source
    # (e.g. "cpt_III.sct_2" = Chapter III, Section 2); None for annexes and sub-provisions.
    division: str | None = None
    children: list[ParsedProvision] = Field(default_factory=list)

    def walk(self) -> Iterator[ParsedProvision]:
        yield self
        for child in self.children:
            yield from child.walk()


class ParsedRegulationVersion(BaseModel):
    regulation_key: str
    short_name: str
    celex_base: str
    celex: str
    kind: Literal["oj", "consolidated"]
    version_date: str | None  # from the consolidated CELEX suffix (YYYY-MM-DD)
    title: str | None
    source_url: str
    cellar_url: str
    retrieved_at: datetime
    raw_sha256: str
    parser_version: str
    amending_acts: list[dict[str, str | None]]
    scope: list[str]
    disclaimer: str | None = None
    provisions: list[ParsedProvision]

    def walk(self) -> Iterator[ParsedProvision]:
        for provision in self.provisions:
            yield from provision.walk()

    def find(self, canonical_id: str) -> ParsedProvision:
        for provision in self.walk():
            if provision.canonical_id == canonical_id:
                return provision
        raise KeyError(canonical_id)
