"""Read-only graph tools shared by the agent and the MCP server.

Every tool has a Pydantic input model (validated before any query runs), runs fixed,
parameterised Cypher in a read transaction, and returns items that carry an ``id`` the agent
must cite: provision uids (``<celex>/<canonical id>``), requirement uids (``req_...``),
section ids (``DOC@version#n``), assessment and rule ids.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from neo4j import Driver
from neo4j.exceptions import ClientError
from pydantic import BaseModel, ConfigDict, Field

from compliance_graph.tools.guard import run_fixed_query, run_read_query

Regulation = Literal["AI Act", "MDR"]
DISCLAIMER = "Research prototype; not legal or regulatory advice."


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchProvisions(_Input):
    query: str = Field(min_length=2, max_length=200, description="Words to search for")
    regulation: Regulation | None = None
    limit: int = Field(default=8, ge=1, le=20)


class GetProvision(_Input):
    regulation: Regulation
    canonical_id: str = Field(
        pattern=r"^(art|anx)_[0-9A-Za-z]+(\.[0-9A-Za-z_.]+)*$",
        description="e.g. art_9.par_2.pt_a or anx_I.sec_17.2",
    )
    as_of: date | None = Field(default=None, description="Text in force on this date")


class ListRequirements(_Input):
    regulation: Regulation | None = None
    provision_prefix: str | None = Field(
        default=None, pattern=r"^(art|anx)_[0-9A-Za-z_.]+$", description="e.g. art_9 or anx_I"
    )
    actor: str | None = Field(default=None, max_length=40)
    limit: int = Field(default=25, ge=1, le=100)


class GetRequirement(_Input):
    uid: str = Field(pattern=r"^req_h?[0-9a-f]{19,20}$")


class AssessmentStatus(_Input):
    assessment_id: str = Field(default="ASM-DA-001", pattern=r"^ASM-[A-Z0-9-]+$")
    status: (
        Literal["gap", "outdated", "partial", "covered", "not_assessed", "not_applicable"] | None
    ) = None
    as_of: date | None = None


class GetAssessment(_Input):
    assessment_id: str = Field(default="ASM-DA-001", pattern=r"^ASM-[A-Z0-9-]+$")


class Contradictions(_Input):
    product: str = Field(default="Doku-Assistent", max_length=80)


class Overlaps(_Input):
    ai_act_provision_prefix: str | None = Field(default=None, pattern=r"^(art|anx)_[0-9A-Za-z_.]+$")
    relations: list[Literal["equivalent", "overlapping", "related"]] = ["equivalent", "overlapping"]


class Applicability(_Input):
    on: date = Field(description="Date to check")
    condition_key: Literal["art_6_1", "general"] = "art_6_1"


class VersionChanges(_Input):
    regulation: Regulation = "AI Act"
    provision_prefix: str | None = Field(default=None, pattern=r"^(art|anx)_[0-9A-Za-z_.]+$")


class SemanticSearch(_Input):
    query: str = Field(
        min_length=2, max_length=300, description="A question or description in plain words"
    )
    scope: Literal["requirements", "sections", "both"] = Field(
        default="both", description="Requirements (legal side), sections (technical file), both"
    )
    regulation: Regulation | None = Field(default=None, description="Filters requirements only")
    limit: int = Field(default=8, ge=1, le=15)
    mode: Literal["hybrid", "vector", "fulltext"] = "hybrid"


class ArtifactVersions(_Input):
    product: str = Field(default="Doku-Assistent", max_length=80)
    kind: Literal["model", "dataset"] | None = None
    as_of: date | None = Field(default=None, description="Which versions were current then")


class ReadCypher(_Input):
    query: str = Field(min_length=6, max_length=2000)
    parameters: dict[str, Any] = Field(default_factory=dict)


# --- implementations ----------------------------------------------------------------------

_CURRENT_VERSION = (
    "NOT EXISTS { MATCH (v:RegulationVersion {celex: p.celex}) WHERE v.valid_to IS NOT NULL }"
)


def search_provisions(driver: Driver, db: str, p: SearchProvisions) -> list[dict]:
    from compliance_graph.evidence.candidates import fulltext_query

    q = fulltext_query(p.query)
    if not q:
        return []
    return run_fixed_query(
        driver,
        db,
        f"""
        CALL db.index.fulltext.queryNodes('provision_text', $q) YIELD node AS p, score
        WHERE ($regulation IS NULL OR p.regulation = $regulation) AND {_CURRENT_VERSION}
        RETURN p.uid AS id, p.regulation AS regulation, p.path AS path, p.heading AS heading,
               substring(p.text, 0, 300) AS text, round(score, 3) AS score
        ORDER BY score DESC LIMIT $limit
        """,
        q=q,
        regulation=p.regulation,
        limit=p.limit,
    )


def get_provision(driver: Driver, db: str, p: GetProvision) -> list[dict]:
    return run_fixed_query(
        driver,
        db,
        """
        MATCH (r:Regulation {short_name: $regulation})-[:HAS_VERSION]->(v:RegulationVersion)
        WHERE ($as_of IS NULL AND v.valid_to IS NULL)
           OR ($as_of IS NOT NULL AND v.valid_from <= $as_of
               AND (v.valid_to IS NULL OR v.valid_to > $as_of))
        MATCH (v)-[:HAS_PROVISION]->(:Provision)-[:HAS_PART*0..]->(p:Provision {canonical_id: $cid})
        RETURN p.uid AS id, p.path AS path, p.heading AS heading, p.full_text AS text,
               v.celex AS text_version, v.kind AS kind, v.valid_from AS valid_from,
               v.valid_to AS valid_to, v.source_url AS source_url,
               p.amendment_markers AS amendment_markers
        """,
        regulation=p.regulation,
        cid=p.canonical_id,
        as_of=p.as_of.isoformat() if p.as_of else None,
    )


def list_requirements(driver: Driver, db: str, p: ListRequirements) -> list[dict]:
    return run_fixed_query(
        driver,
        db,
        """
        MATCH (unit:Provision)-[:STATES]->(r:Requirement)-[:QUOTES]->(q:Provision)
        WHERE r.review_status IN ['proposed', 'accepted']
          AND ($regulation IS NULL OR unit.regulation = $regulation)
          AND ($prefix IS NULL OR q.canonical_id = $prefix
               OR q.canonical_id STARTS WITH $prefix + '.')
          AND ($actor IS NULL OR r.actor = $actor)
        RETURN r.uid AS id, unit.regulation AS regulation, q.path AS provision,
               q.uid AS provision_id, r.actor AS actor, r.modality AS modality,
               r.statement AS statement,
               r.review_status AS review_status
        ORDER BY q.uid, r.quote_start LIMIT $limit
        """,
        regulation=p.regulation,
        prefix=p.provision_prefix,
        actor=p.actor,
        limit=p.limit,
    )


def get_requirement(driver: Driver, db: str, p: GetRequirement) -> list[dict]:
    return run_fixed_query(
        driver,
        db,
        """
        MATCH (unit:Provision)-[:STATES]->(r:Requirement {uid: $uid})-[:QUOTES]->(q:Provision)
        MATCH (v:RegulationVersion {celex: q.celex})
        OPTIONAL MATCH (r)-[:ACTOR_BASIS]->(basis:Provision)
        OPTIONAL MATCH (r)-[:EXTRACTED_IN]->(run:ExtractionRun)
        OPTIONAL MATCH (r)-[:REVISES]->(orig:Requirement)
        RETURN r.uid AS id, r.statement AS statement, r.actor AS actor,
               r.actor_explicit AS actor_explicit, r.modality AS modality,
               r.source_quote AS source_quote, q.uid AS quoted_provision_id, q.path AS provision,
               v.celex AS text_version, v.source_url AS source_url,
               basis.uid AS actor_basis_id, basis.path AS actor_basis,
               r.extraction_method AS method,
               collect(DISTINCT run.provider + ':' + run.model) AS produced_by,
               r.review_status AS review_status, r.reviewed_by AS reviewed_by,
               orig.uid AS revises
        """,
        uid=p.uid,
    )


def assessment_status(driver: Driver, db: str, p: AssessmentStatus) -> list[dict]:
    from compliance_graph.analysis.gaps import requirement_statuses

    statuses = requirement_statuses(driver, db, p.assessment_id, as_of=p.as_of)
    out = []
    for s in statuses:
        if p.status is not None and s.status != p.status:
            continue
        evidence = [
            {
                "id": e.section,
                "label": e.label,
                "strength": e.strength,
                "current": e.current,
                "stale_because": e.stale or None,
            }
            for e in s.evidence
            if e.status != "rejected"
        ]
        out.append(
            {
                "id": s.uid,
                "assessment_id": p.assessment_id,
                "regulation": s.regulation,
                "provision": s.quoted_path,
                "statement": s.statement,
                "status": s.status,
                "evidence": evidence,
            }
        )
    return out


def get_assessment(driver: Driver, db: str, p: GetAssessment) -> list[dict]:
    return run_fixed_query(
        driver,
        db,
        """
        MATCH (a:Assessment {id: $id})-[:ABOUT]->(product:Product)
        OPTIONAL MATCH (a)-[:CITES]->(c)
        WITH a, product, collect(DISTINCT {id: coalesce(c.uid, c.id),
             label: coalesce(c.regulation + ' ' + c.path, c.label)}) AS cites
        RETURN a.id AS id, product.name AS product, a.question AS question,
               a.assumptions AS assumptions, a.reasoning AS reasoning,
               a.conclusion AS conclusion, a.applicability_rationale AS applicability,
               [c IN cites WHERE c.id IS NOT NULL] AS cites
        """,
        id=p.assessment_id,
    )


def contradictions(driver: Driver, db: str, p: Contradictions) -> list[dict]:
    from compliance_graph.analysis.gaps import contradictions as find

    return [
        {
            "id": f"{c.a}|{c.b}",
            "section_a_id": c.a,
            "section_a": c.a_label,
            "quote_a": c.quote_a,
            "section_b_id": c.b,
            "section_b": c.b_label,
            "quote_b": c.quote_b,
            "rationale": c.rationale,
            "status": c.status,
        }
        for c in find(driver, db, p.product)
    ]


def overlaps(driver: Driver, db: str, p: Overlaps) -> list[dict]:
    return run_fixed_query(
        driver,
        db,
        """
        MATCH (a:Requirement)-[o:OVERLAPS_WITH]->(m:Requirement)
        WHERE o.relation IN $relations AND o.status <> 'rejected'
        MATCH (a)-[:QUOTES]->(qa:Provision), (m)-[:QUOTES]->(qm:Provision)
        WHERE $prefix IS NULL OR qa.canonical_id = $prefix
           OR qa.canonical_id STARTS WITH $prefix + '.'
        RETURN a.uid + '|' + m.uid AS id, a.uid AS ai_act_requirement_id,
               qa.path AS ai_act_provision, m.uid AS mdr_requirement_id,
               qm.path AS mdr_provision, o.relation AS relation,
               o.rationale AS rationale, o.status AS status
        ORDER BY qa.uid, qm.uid
        """,
        relations=p.relations,
        prefix=p.ai_act_provision_prefix,
    )


def applicability(driver: Driver, db: str, p: Applicability) -> list[dict]:
    return run_fixed_query(
        driver,
        db,
        """
        MATCH (:Regulation {short_name: 'AI Act'})-[:HAS_VERSION]->(v:RegulationVersion)
        WHERE v.valid_from <= $on AND (v.valid_to IS NULL OR v.valid_to > $on)
        MATCH (rule:ApplicationRule {condition_key: $key})-[:STATED_IN]->(p:Provision)
        WHERE p.celex = v.celex
        RETURN rule.id AS id, rule.condition AS condition, v.celex AS text_version_in_force,
               p.uid AS stated_in_id, p.path AS stated_in, rule.quote AS quote,
               rule.applies_from AS applies_from, rule.applies_from <= $on AS applies_on_date,
               rule.note AS note, rule.method AS method
        """,
        on=p.on.isoformat(),
        key=p.condition_key,
    )


def version_changes(driver: Driver, db: str, p: VersionChanges) -> list[dict]:
    return run_fixed_query(
        driver,
        db,
        """
        MATCH (old:Provision {regulation: $regulation})-[n:NEXT_VERSION]->(new:Provision)
        WHERE n.own_text_changed AND ($prefix IS NULL OR old.canonical_id STARTS WITH $prefix)
        RETURN new.uid AS id, old.uid AS previous_id, old.path AS provision, 'changed' AS change,
               old.celex AS from_version, new.celex AS to_version, n.reasons AS why
        UNION
        MATCH (p:Provision {regulation: $regulation})-[r:REMOVED_IN]->(v:RegulationVersion)
        WHERE $prefix IS NULL OR p.canonical_id STARTS WITH $prefix
        RETURN p.uid AS id, null AS previous_id, p.path AS provision, 'removed' AS change,
               p.celex AS from_version, v.celex AS to_version, r.reasons AS why
        UNION
        MATCH (p:Provision {regulation: $regulation})-[r:ADDED_IN]->(v:RegulationVersion)
        WHERE $prefix IS NULL OR p.canonical_id STARTS WITH $prefix
        RETURN p.uid AS id, null AS previous_id, p.path AS provision, 'added' AS change,
               null AS from_version, v.celex AS to_version, r.reasons AS why
        """,
        regulation=p.regulation,
        prefix=p.provision_prefix,
    )


def artifact_versions(driver: Driver, db: str, p: ArtifactVersions) -> list[dict]:
    return run_fixed_query(
        driver,
        db,
        """
        MATCH (:Product {name: $product})-[:USES]->(a:Artifact)
        WHERE $kind IS NULL OR a.kind = $kind
        OPTIONAL MATCH (next:Artifact)-[:SUPERSEDES]->(a)
        RETURN a.id AS id, a.kind AS kind, a.key AS key, a.name AS name, a.version AS version,
               a.valid_from AS released, next.valid_from AS superseded_on,
               next.id AS superseded_by_id,
               a.valid_from <= coalesce($as_of, '9999-12-31')
                 AND (next IS NULL OR next.valid_from > coalesce($as_of, '9999-12-31'))
                 AS current_on_date,
               a.change_note AS change_note, a.sha256 AS sha256,
               [(a)-[:EVALUATED_ON]->(d:Artifact) | d.id] AS evaluated_on,
               [(s:Section)-[r:DESCRIBES]->(a) | {id: s.id, label: s.label, note: r.note}]
                 AS described_by
        ORDER BY kind, key, released
        """,
        product=p.product,
        kind=p.kind,
        as_of=p.as_of.isoformat() if p.as_of else None,
    )


def read_cypher(driver: Driver, db: str, p: ReadCypher) -> list[dict]:
    return run_read_query(driver, db, p.query, p.parameters)


# --- semantic search: hybrid retrieval + graph neighbourhood (GraphRAG) ---------------------

_embedder: Any = None  # an evaluation.embeddings.Embedder, built on first use


def set_embedder(embedder: Any) -> None:
    """Use this embedder for query vectors (tests; or a preloaded model in a long process).

    It must be the model the graph was embedded with: vector hits are restricted to nodes whose
    ``embedding_model`` equals ``embedder.name``.
    """
    global _embedder
    _embedder = embedder


def _get_embedder() -> Any:
    global _embedder
    if _embedder is None:
        from compliance_graph.config import get_settings
        from compliance_graph.evaluation.embeddings import E5Embedder

        settings = get_settings()
        try:
            _embedder = E5Embedder(
                settings.embedding_model, cache_dir=settings.data_dir.parent / "models"
            )
        except RuntimeError as exc:
            raise ToolError(f"{exc} Use mode 'fulltext' instead.") from exc
    return _embedder


def rrf(rankings: dict[str, list[str]], k: int = 60) -> list[tuple[str, float, list[str]]]:
    """Reciprocal-rank fusion of named rankings -> (key, score, retrievers that found it)."""
    scores: dict[str, float] = {}
    found_by: dict[str, list[str]] = {}
    for name, ranked in rankings.items():
        for rank, key in enumerate(ranked, start=1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
            found_by.setdefault(key, []).append(name)
    order = sorted(scores, key=lambda key: (-scores[key], key))
    return [(key, scores[key], found_by[key]) for key in order]


def interleave(a: list, b: list) -> list:
    """Alternate two ranked lists (legal side and product side both get slots), starting with
    the list whose best hit scores higher; items are (score, ...) tuples."""
    if a and b and b[0][0] > a[0][0]:
        a, b = b, a
    out = []
    for i in range(max(len(a), len(b))):
        out += a[i : i + 1] + b[i : i + 1]
    return out


_REQUIREMENT_HIT = """
    WITH r, score WHERE r.review_status IN ['proposed', 'accepted']
    MATCH (unit:Provision)-[:STATES]->(r)
    WHERE $regulation IS NULL OR unit.regulation = $regulation
    RETURN r.uid AS key ORDER BY score DESC
"""

_SECTION_HIT = """
    MATCH (d:Document)-[:HAS_SECTION]->(s)
    RETURN s.id AS id, d.doc_key + '|' + s.text_sha256 AS key, d.valid_to IS NULL AS current
    ORDER BY score DESC
"""


def _requirement_rankings(
    driver: Driver, db: str, p: SemanticSearch, vector: list[float] | None, fetch: int
) -> dict[str, list[str]]:
    from compliance_graph.evidence.candidates import fulltext_query

    rankings: dict[str, list[str]] = {}
    if vector is not None:
        rows = run_fixed_query(
            driver,
            db,
            "CALL db.index.vector.queryNodes('requirement_embedding', $fetch, $vector) "
            "YIELD node AS r, score WHERE r.embedding_model = $model" + _REQUIREMENT_HIT,
            fetch=fetch,
            vector=vector,
            model=_get_embedder().name,
            regulation=p.regulation,
        )
        rankings["vector"] = [row["key"] for row in rows]
    q = fulltext_query(p.query)
    if p.mode != "vector" and q:
        rows = run_fixed_query(
            driver,
            db,
            "CALL db.index.fulltext.queryNodes('requirement_statement', $q, {limit: $fetch}) "
            "YIELD node AS r, score" + _REQUIREMENT_HIT,
            q=q,
            fetch=fetch,
            regulation=p.regulation,
        )
        rankings["fulltext"] = [row["key"] for row in rows]
    return rankings


def _section_rankings(
    driver: Driver, db: str, p: SemanticSearch, vector: list[float] | None, fetch: int
) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Rankings over section *texts*: identical text in several versions of a document is one
    hit, represented by its current version where there is one."""
    from compliance_graph.evidence.candidates import fulltext_query

    raw: dict[str, list[dict]] = {}
    if vector is not None:
        raw["vector"] = run_fixed_query(
            driver,
            db,
            "CALL db.index.vector.queryNodes('section_embedding', $fetch, $vector) "
            "YIELD node AS s, score WHERE s.embedding_model = $model" + _SECTION_HIT,
            fetch=fetch,
            vector=vector,
            model=_get_embedder().name,
        )
    q = fulltext_query(p.query)
    if p.mode != "vector" and q:
        raw["fulltext"] = run_fixed_query(
            driver,
            db,
            "CALL db.index.fulltext.queryNodes('section_text', $q, {limit: $fetch}) "
            "YIELD node AS s, score" + _SECTION_HIT,
            q=q,
            fetch=fetch,
        )
    representative: dict[str, tuple[str, bool]] = {}
    rankings: dict[str, list[str]] = {}
    for name, rows in raw.items():
        ranked: list[str] = []
        for row in rows:
            kept = representative.get(row["key"])
            if kept is None or (row["current"] and not kept[1]):
                representative[row["key"]] = (row["id"], row["current"])
            if row["key"] not in ranked:
                ranked.append(row["key"])
        rankings[name] = ranked
    return rankings, {key: sid for key, (sid, _) in representative.items()}


def _expand_requirements(driver: Driver, db: str, uids: list[str]) -> dict[str, dict]:
    rows = run_fixed_query(
        driver,
        db,
        """
        UNWIND $uids AS uid
        MATCH (unit:Provision)-[:STATES]->(r:Requirement {uid: uid})-[:QUOTES]->(q:Provision)
        RETURN r.uid AS id, unit.regulation AS regulation, q.path AS provision,
               q.uid AS provision_id, q.canonical_id AS canonical_id, q.celex AS text_version,
               r.statement AS statement, r.actor AS actor, r.modality AS modality,
               r.review_status AS review_status,
               [(d:Document)-[:HAS_SECTION]->(s:Section)-[e:EVIDENCES]->(r)
                WHERE coalesce(e.status, 'proposed') <> 'rejected'
                | {id: s.id, label: s.label, strength: e.strength, status: e.status,
                   current: d.valid_to IS NULL}] AS evidence,
               [(r)-[o:OVERLAPS_WITH]-(m:Requirement)-[:QUOTES]->(mq:Provision)
                WHERE coalesce(o.status, 'proposed') <> 'rejected'
                | {id: m.uid, provision: mq.regulation + ' ' + mq.path,
                   relation: o.relation}] AS overlaps
        """,
        uids=uids,
    )
    return {row["id"]: row for row in rows}


def _expand_sections(driver: Driver, db: str, ids: list[str]) -> dict[str, dict]:
    rows = run_fixed_query(
        driver,
        db,
        """
        UNWIND $ids AS sid
        MATCH (d:Document)-[:HAS_SECTION]->(s:Section {id: sid})
        RETURN s.id AS id, d.doc_key AS document, d.version AS version,
               d.valid_to IS NULL AS current,
               [(n:Document)-[:SUPERSEDES]->(d) | n.doc_key + ' v' + n.version][0]
                 AS superseded_by,
               s.label AS label, s.heading AS heading, substring(s.text, 0, 400) AS text,
               [(s)-[e:EVIDENCES]->(r:Requirement)-[:QUOTES]->(q:Provision)
                WHERE coalesce(e.status, 'proposed') <> 'rejected'
                | {id: r.uid, provision: q.regulation + ' ' + q.path,
                   strength: e.strength}][..10] AS evidences
        """,
        ids=ids,
    )
    return {row["id"]: row for row in rows}


def semantic_search(driver: Driver, db: str, p: SemanticSearch) -> list[dict]:
    vector = _get_embedder().embed([p.query], prefix="query: ")[0] if p.mode != "fulltext" else None
    fetch = max(30, 3 * p.limit)
    req_hits: list[tuple[float, str, str, list[str]]] = []  # (score, kind, id, found_by)
    sec_hits: list[tuple[float, str, str, list[str]]] = []
    if p.scope in ("requirements", "both"):
        fused = rrf(_requirement_rankings(driver, db, p, vector, fetch))[: p.limit]
        req_hits = [(score, "requirement", uid, by) for uid, score, by in fused]
    if p.scope in ("sections", "both"):
        rankings, section_of = _section_rankings(driver, db, p, vector, fetch)
        fused = rrf(rankings)[: p.limit]
        sec_hits = [(score, "section", section_of[key], by) for key, score, by in fused]
    hits = interleave(req_hits, sec_hits)[: p.limit]
    reqs = _expand_requirements(driver, db, [h[2] for h in hits if h[1] == "requirement"])
    secs = _expand_sections(driver, db, [h[2] for h in hits if h[1] == "section"])
    out = []
    for score, kind, hit_id, by in hits:
        node = (reqs if kind == "requirement" else secs).get(hit_id)
        if node is not None:
            out.append({"kind": kind, "score": round(score, 4), "found_by": by, **node})
    return out


# --- registry ------------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[_Input]
    run: Callable[[Driver, str, Any], list[dict]]

    def json_schema(self) -> dict:
        from compliance_graph.llm import inline_refs

        return inline_refs(self.input_model.model_json_schema())


TOOLS: dict[str, ToolSpec] = {
    t.name: t
    for t in [
        ToolSpec(
            "search_provisions",
            "Full-text search over the current text of the ingested AI Act and MDR provisions.",
            SearchProvisions,
            search_provisions,
        ),
        ToolSpec(
            "semantic_search",
            "Search by meaning (embeddings + full text, fused) over extracted requirements and "
            "technical-file sections. Each requirement hit comes with its quoted provision, the "
            "sections proposed as evidence and overlapping requirements; each section hit with "
            "its document version and the requirements it evidences. Use for paraphrased "
            "questions where exact legal wording is unknown.",
            SemanticSearch,
            semantic_search,
        ),
        ToolSpec(
            "get_provision",
            "Text of one provision (current, or as in force on a date), "
            "with its text version, source URL and amendment markers.",
            GetProvision,
            get_provision,
        ),
        ToolSpec(
            "list_requirements",
            "Atomic requirements extracted from provisions, filtered "
            "by regulation, provision prefix and actor.",
            ListRequirements,
            list_requirements,
        ),
        ToolSpec(
            "get_requirement",
            "Full provenance of one requirement: quote, provision, text "
            "version, actor basis, who produced it, review status.",
            GetRequirement,
            get_requirement,
        ),
        ToolSpec(
            "assessment_status",
            "Evidence status of the requirements in an assessment's "
            "scope (covered/partial/outdated/gap/not_applicable), optionally as of a date.",
            AssessmentStatus,
            assessment_status,
        ),
        ToolSpec(
            "get_assessment",
            "An assessment's question, assumptions, reasoning, conclusion and cited "
            "provisions/sections (e.g. ASM-DA-001 baseline, ASM-DA-002 what-if on the intended "
            "purpose).",
            GetAssessment,
            get_assessment,
        ),
        ToolSpec(
            "contradictions",
            "Proposed contradictions between sections of the product's "
            "current technical documents.",
            Contradictions,
            contradictions,
        ),
        ToolSpec(
            "overlaps", "AI Act requirements that overlap MDR requirements.", Overlaps, overlaps
        ),
        ToolSpec(
            "applicability",
            "Whether the AI Act requirements for a classification route "
            "apply on a date, per the text version in force then (curated, quote-verified "
            "rule).",
            Applicability,
            applicability,
        ),
        ToolSpec(
            "version_changes",
            "Provisions changed, added or removed between text "
            "versions, with the amending act as reason.",
            VersionChanges,
            version_changes,
        ),
        ToolSpec(
            "artifact_versions",
            "Model and dataset versions of a product: release dates, what superseded them, "
            "which dataset each model was evaluated on, and which document sections state "
            "results for that exact version (evidence from them is stale once the version is "
            "replaced).",
            ArtifactVersions,
            artifact_versions,
        ),
        ToolSpec(
            "read_cypher",
            "Run a read-only, parameterised Cypher query (guarded: no "
            "writes, no LOAD CSV, only allow-listed procedures; max 200 rows).",
            ReadCypher,
            read_cypher,
        ),
    ]
}


class ToolError(ValueError):
    """Invalid tool name or input; returned to the model as an error, never raised past it."""


def call_tool(driver: Driver, database: str, name: str, arguments: dict[str, Any]) -> list[dict]:
    spec = TOOLS.get(name)
    if spec is None:
        raise ToolError(f"Unknown tool {name!r}; available: {', '.join(TOOLS)}")
    try:
        params = spec.input_model.model_validate(arguments)
    except Exception as exc:
        raise ToolError(f"Invalid input for {name}: {exc}") from exc
    try:
        return spec.run(driver, database, params)
    except ClientError as exc:
        # A query the database rejects (syntax, type or semantic error in model-written Cypher)
        # goes back to the caller as a tool error so the model can correct it. Infrastructure
        # failures (database unavailable, ...) are not ClientErrors and still fail loudly.
        detail = getattr(exc, "message", None) or str(exc)
        raise ToolError(f"Query failed: {getattr(exc, 'code', 'ClientError')}: {detail}") from exc


def cited_ids(results: list[dict]) -> set[str]:
    """Every id-like value in tool results (top level and one level of nesting)."""
    ids: set[str] = set()
    for row in results:
        for key, value in row.items():
            if (key == "id" or key.endswith("_id")) and isinstance(value, str):
                ids.add(value)
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, dict) and isinstance(item.get("id"), str):
                        ids.add(item["id"])
    return ids
