"""What the LLM must return for one provision, and what we store per requirement."""

from __future__ import annotations

import hashlib
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from compliance_graph.parsing.text import normalize

Actor = Literal[
    "provider",
    "deployer",
    "manufacturer",
    "authorised_representative",
    "importer",
    "distributor",
    "notified_body",
    "member_state",
    "commission",
    "other",
]
Modality = Literal["shall", "shall_not", "should", "may"]

ACTORS: tuple[str, ...] = Actor.__args__  # type: ignore[attr-defined]
MODALITIES: tuple[str, ...] = Modality.__args__  # type: ignore[attr-defined]


class ExtractedRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    statement: str = Field(
        min_length=10,
        max_length=700,
        description=(
            "One atomic requirement as a self-contained English sentence that starts with the "
            "obliged party, e.g. 'The provider shall keep the technical documentation up to "
            "date.' Resolve 'it'/'they' and cross-references to the extent the text allows."
        ),
    )
    actor: Actor = Field(description="The party the requirement obliges, permits or addresses.")
    actor_explicit: bool = Field(
        description=(
            "true if the provision text names the obliged party for this requirement, also "
            "when it is named only in the introductory words of a list ('manufacturers "
            "shall: (a) ...'); false if the text is phrased on the product or a document "
            "('High-risk AI systems shall ...', 'Devices shall ...', 'The documentation shall "
            "contain ...') and the actor follows from the regulation's general responsibility "
            "rule."
        )
    )
    modality: Modality = Field(
        description="shall = obligation, shall_not = prohibition, should, may = permission."
    )
    source_quote: str = Field(
        min_length=8,
        description=(
            "Verbatim, contiguous span copied character for character from the provision text "
            "(not from the context). The shortest span that grounds this requirement. No "
            "ellipses, no paraphrase, no added or removed words."
        ),
    )
    references: list[str] = Field(
        default_factory=list,
        max_length=10,
        description="Other provisions this requirement cites, as written: 'Article 72'.",
    )


class ExtractionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirements: list[ExtractedRequirement] = Field(
        max_length=40,
        description="All requirements in the provision text; empty if it states none.",
    )


def requirement_uid(unit_uid: str, quote: str, actor: str, modality: str) -> str:
    """Stable identity: same provision, quote span, actor and modality -> same requirement."""
    key = "|".join([unit_uid, normalize(quote).casefold(), actor, modality])
    return "req_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]
