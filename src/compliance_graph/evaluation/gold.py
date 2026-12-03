"""Hand-written gold requirements for the extraction eval (``evals/gold/requirements.json``)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from compliance_graph.extraction.schema import Actor, Modality

GOLD_FILE = "requirements.json"


class GoldRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    statement: str
    actor: Actor
    actor_explicit: bool
    modality: Modality
    source_quote: str
    note: str | None = None


class GoldProvision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    regulation: Literal["ai_act", "mdr"]
    canonical_id: str
    path: str
    requirements: list[GoldRequirement]


class GoldSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    status: Literal["draft", "reviewed"]
    annotator: str
    reviewed_by: str | None = None
    guidelines: str
    provisions: list[GoldProvision] = Field(min_length=1)


def load_gold_set(gold_dir: Path) -> GoldSet:
    path = gold_dir / GOLD_FILE
    return GoldSet.model_validate(json.loads(path.read_text(encoding="utf-8")))


def load_gold(gold_dir: Path) -> list[GoldProvision]:
    return load_gold_set(gold_dir).provisions
