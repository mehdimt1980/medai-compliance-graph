"""Answer schemas for evidence linking and contradiction checks."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Verdict = Literal["full", "partial", "none"]


class SectionJudgement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section: str = Field(description="Candidate label as given in the prompt, e.g. 'S1'.")
    verdict: Verdict
    quote: str | None = Field(
        description="Verbatim span of the section text supporting the verdict; null for none."
    )
    rationale: str = Field(min_length=5, max_length=600)
    confidence: float = Field(ge=0.0, le=1.0)


class EvidenceAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    judgements: list[SectionJudgement] = Field(max_length=12)


class ContradictionAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contradicts: bool
    quote_a: str | None = Field(description="Verbatim span from section A, or null.")
    quote_b: str | None = Field(description="Verbatim span from section B, or null.")
    rationale: str = Field(min_length=5, max_length=600)
    confidence: float = Field(ge=0.0, le=1.0)
