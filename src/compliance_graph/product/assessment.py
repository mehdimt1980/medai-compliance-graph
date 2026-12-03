"""An Assessment: a reasoned, cited answer that depends on explicit assumptions.

Classification of a product is never stored as a fact. It is an Assessment node whose
conclusion is conditional on its assumptions and whose reasoning CITES stored provisions and
technical-file sections. Its scope (IN_SCOPE provisions) defines which requirements the gap
analysis checks.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from neo4j import Driver
from pydantic import BaseModel, Field

from compliance_graph.graph.load import provision_uid
from compliance_graph.parsing.model import ParsedRegulationVersion

RegulationKey = Literal["ai_act", "mdr"]


class AssessmentError(ValueError):
    """The assessment cites something that does not exist."""


class ReasoningStep(BaseModel):
    text: str
    cites: list[str] = Field(min_length=1)  # "ai_act:<canonical_id>" or "section:<id>"


class AppliesTo(BaseModel):
    """Which requirements count for the gap analysis (others are reported as not applicable)."""

    actors: list[str] = Field(min_length=1)
    modalities: list[str] = Field(min_length=1)
    rationale: str


class Assessment(BaseModel):
    id: str
    synthetic: bool
    product: str
    question: str
    assumptions: list[str] = Field(min_length=1)
    reasoning: list[ReasoningStep] = Field(min_length=1)
    conclusion: str
    applies_to: AppliesTo
    scope: dict[RegulationKey, list[str]]


def load_assessment(path: Path, allow_real: bool = False) -> Assessment:
    """``allow_real``: accept an assessment of a real product (only from data/private/ or a
    folder outside the repository, see documents.real_documents_allowed)."""
    assessment = Assessment.model_validate(json.loads(path.read_text(encoding="utf-8")))
    if not assessment.synthetic and not allow_real:
        raise AssessmentError(
            f"{path.name}: an assessment of a real product; keep it in data/private/ or a "
            "folder outside the repository"
        )
    return assessment


def resolve(
    assessment: Assessment,
    versions: dict[str, ParsedRegulationVersion],
    section_ids: set[str],
) -> tuple[list[str], list[str], list[str]]:
    """(cited provision uids, cited section ids, in-scope provision uids); fails on bad refs."""

    def provision(ref_key: str, canonical_id: str) -> str:
        version = versions.get(ref_key)
        if version is None:
            raise AssessmentError(f"Unknown regulation {ref_key!r}")
        try:
            version.find(canonical_id)
        except KeyError:
            raise AssessmentError(
                f"{ref_key}:{canonical_id} is not an ingested provision"
            ) from None
        return provision_uid(version.celex, canonical_id)

    cited_provisions: list[str] = []
    cited_sections: list[str] = []
    for step in assessment.reasoning:
        for ref in step.cites:
            kind, _, target = ref.partition(":")
            if kind == "section":
                if target not in section_ids:
                    raise AssessmentError(f"{ref} is not a section of the technical file")
                cited_sections.append(target)
            else:
                cited_provisions.append(provision(kind, target))
    scope = [provision(key, cid) for key, ids in assessment.scope.items() for cid in ids]
    return (
        list(dict.fromkeys(cited_provisions)),
        list(dict.fromkeys(cited_sections)),
        scope,
    )


def store_assessment(
    driver: Driver,
    database: str,
    assessment: Assessment,
    cited_provisions: list[str],
    cited_sections: list[str],
    scope: list[str],
) -> None:
    now = datetime.now(UTC).isoformat()
    driver.execute_query(
        """
        MATCH (product:Product {name: $product})
        MERGE (a:Assessment {id: $id})
          ON CREATE SET a.created_at = $now
        SET a.question = $question, a.assumptions = $assumptions,
            a.reasoning = $reasoning, a.conclusion = $conclusion, a.recorded_at = $now,
            a.method = 'human-authored (synthetic)',
            a.applicable_actors = $actors, a.applicable_modalities = $modalities,
            a.applicability_rationale = $applicability
        MERGE (a)-[:ABOUT]->(product)
        WITH a
        CALL (a) {
          UNWIND $cited_provisions AS uid
          MATCH (p:Provision {uid: uid})
          MERGE (a)-[:CITES]->(p)
        }
        CALL (a) {
          UNWIND $cited_sections AS sid
          MATCH (s:Section {id: sid})
          MERGE (a)-[:CITES]->(s)
        }
        CALL (a) {
          UNWIND range(0, size($scope) - 1) AS i
          MATCH (p:Provision {uid: $scope[i]})
          MERGE (a)-[r:IN_SCOPE]->(p)
          SET r.order = i
        }
        """,
        product=assessment.product,
        id=assessment.id,
        question=assessment.question,
        assumptions=assessment.assumptions,
        reasoning=[f"{s.text} [{'; '.join(s.cites)}]" for s in assessment.reasoning],
        conclusion=assessment.conclusion,
        actors=assessment.applies_to.actors,
        modalities=assessment.applies_to.modalities,
        applicability=assessment.applies_to.rationale,
        cited_provisions=cited_provisions,
        cited_sections=cited_sections,
        scope=scope,
        now=now,
        database_=database,
    )
