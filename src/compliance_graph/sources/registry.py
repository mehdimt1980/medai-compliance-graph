"""Which regulations we ingest and which parts of them are in scope.

Only identifiers live here (CELEX numbers, EUR-Lex element ids, canonical provision ids). No
legal facts: dates, titles and texts come from the downloaded documents and Cellar metadata.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ScopeItem:
    """A top-level element (article or annex) to ingest.

    ``include`` optionally narrows the element to some descendants (by canonical id). Ancestors
    of included nodes are kept as partial nodes; included nodes keep their full subtree.
    """

    element_id: str
    include: tuple[str, ...] = ()
    #: Whether requirements are extracted from this element. Definitions, application dates
    #: and lists of legislation are ingested for citation but state no obligations.
    extract: bool = True


@dataclass(frozen=True)
class ImplicitActor:
    """The party obliged by requirements phrased on the product ("Devices shall ...").

    ``basis`` is the canonical id of the ingested provision that makes this party responsible,
    so the attribution traces to legal text instead of to memory.
    """

    actor: str
    basis: str


@dataclass(frozen=True)
class RegulationSpec:
    key: str
    celex_base: str
    short_name: str
    scope: tuple[ScopeItem, ...] = field(default_factory=tuple)
    implicit_actor: ImplicitActor | None = None


REGULATIONS: dict[str, RegulationSpec] = {
    "ai_act": RegulationSpec(
        key="ai_act",
        celex_base="32024R1689",
        short_name="AI Act",
        scope=(
            # definitions (provider, deployer, intended purpose, ...)
            ScopeItem("art_3", extract=False),
            ScopeItem("art_6"),  # classification rules for high-risk AI systems
            *(ScopeItem(f"art_{n}") for n in range(9, 16)),  # Chapter III Section 2
            ScopeItem("art_16"),  # obligations of providers of high-risk AI systems
            ScopeItem("art_17"),  # quality management system
            ScopeItem("art_113", extract=False),  # entry into force and application
            # Union harmonisation legislation (lists the MDR)
            ScopeItem("anx_I", extract=False),
            ScopeItem("anx_IV"),  # technical documentation
        ),
        implicit_actor=ImplicitActor(actor="provider", basis="art_16.pt_a"),
    ),
    "mdr": RegulationSpec(
        key="mdr",
        celex_base="32017R0745",
        short_name="MDR",
        scope=(
            # definitions ('medical device', 'intended purpose', ...), for citation only
            ScopeItem("art_2", extract=False),
            ScopeItem("art_10"),  # general obligations of manufacturers
            # Annex I Chapter I (GSPR 1-9) and the software-related Section 17 of Chapter II.
            ScopeItem("anx_I", include=("anx_I.ch_I", "anx_I.sec_17")),
            ScopeItem("anx_II"),  # technical documentation
            # classification rule for software (Rule 11, Section 6.3), for citation only
            ScopeItem("anx_VIII", include=("anx_VIII.sec_6.3",), extract=False),
        ),
        implicit_actor=ImplicitActor(actor="manufacturer", basis="art_10.par_1"),
    ),
}


def get_spec(key: str) -> RegulationSpec:
    try:
        return REGULATIONS[key]
    except KeyError:
        known = ", ".join(sorted(REGULATIONS))
        raise KeyError(f"Unknown regulation {key!r}. Known: {known}") from None


def eurlex_url(celex: str) -> str:
    """Human-facing EUR-Lex page for a CELEX number (the canonical citation link)."""
    return f"https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:{celex}"
