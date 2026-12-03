"""End-to-end graph checks against a throwaway Neo4j (Docker via testcontainers)."""

import json
from pathlib import Path

import pytest

from compliance_graph.extraction.extractor import run_extraction
from compliance_graph.graph.load import load_regulation_version
from compliance_graph.graph.requirements import store_extraction_run
from compliance_graph.graph.schema import apply_schema
from compliance_graph.parsing.consolidated import parse_regulation
from compliance_graph.providers.fake_provider import FakeProvider
from compliance_graph.review import store
from compliance_graph.sources.cellar import RawDocumentMeta
from compliance_graph.sources.registry import ImplicitActor, RegulationSpec, ScopeItem

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parent / "fixtures" / "consolidated_sample.xhtml"
CELEX = "02024R1689-20260101"
SPEC = RegulationSpec(
    key="test",
    celex_base="32024R1689",
    short_name="Test Act",
    scope=(ScopeItem("art_9"), ScopeItem("art_10"), ScopeItem("anx_I")),
    implicit_actor=ImplicitActor(actor="provider", basis="art_9.par_1"),
)
DB = "neo4j"


@pytest.fixture(scope="module")
def driver():
    testcontainers = pytest.importorskip("testcontainers.neo4j")
    try:
        container = testcontainers.Neo4jContainer("neo4j:5.26-community")
        container.start()
    except Exception as exc:  # Docker missing or not reachable
        pytest.skip(f"Docker/Neo4j not available: {exc}")
    try:
        drv = container.get_driver()
        yield drv
        drv.close()
    finally:
        container.stop()


@pytest.fixture(scope="module")
def version():
    meta = RawDocumentMeta(
        celex=CELEX,
        celex_base="32024R1689",
        title="Fixture regulation",
        source_url="https://eur-lex.europa.eu/fixture",
        cellar_url="http://publications.europa.eu/fixture",
        content_type="application/xhtml+xml",
        retrieved_at="2026-12-03T00:00:00Z",
        sha256="0" * 64,
        amending_acts=[{"celex": "32026R1744", "title": "Amending act", "relation": "amends"}],
    )
    parsed, issues = parse_regulation(FIXTURE.read_bytes(), SPEC, meta)
    assert issues == []
    return parsed


def count(driver, query: str, **params) -> int:
    records, _, _ = driver.execute_query(query, params, database_=DB)
    return records[0][0]


def test_schema_and_load_are_idempotent_and_shape_is_right(driver, version) -> None:
    apply_schema(driver, DB, 768)
    apply_schema(driver, DB, 768)
    first = load_regulation_version(driver, DB, version)
    second = load_regulation_version(driver, DB, version)
    assert first == second

    n_provisions = sum(1 for _ in version.walk())
    assert count(driver, "MATCH (p:Provision) RETURN count(p)") == n_provisions
    assert count(driver, "MATCH ()-[r:HAS_PART]->() RETURN count(r)") == n_provisions - 3
    assert count(driver, "MATCH (:RegulationVersion)-[r:HAS_PROVISION]->() RETURN count(r)") == 3
    records, _, _ = driver.execute_query(
        """
        MATCH (:Regulation {celex_base: '32024R1689'})-[:HAS_VERSION]->(v)
              -[:HAS_PROVISION]->(a:Provision {canonical_id: 'art_9'})
              -[:HAS_PART]->(par)-[:HAS_PART]->(pt {canonical_id: 'art_9.par_2.pt_b'})
        MATCH (v)-[:AMENDED_BY]->(m:Regulation)
        RETURN v.celex AS celex, par.path AS par, pt.path AS pt, pt.validity_status AS validity,
               m.celex_base AS amending
        """,
        database_=DB,
    )
    assert dict(records[0]) == {
        "celex": CELEX,
        "par": "Art. 9(2)",
        "pt": "Art. 9(2)(b)",
        "validity": "unverified",
        "amending": "32026R1744",
    }
    markers = count(
        driver,
        "MATCH (p:Provision {canonical_id: 'art_10.par_4'}) RETURN size(p.amendment_markers)",
    )
    assert markers == 1


def respond(system: str, messages) -> str:
    text = messages[0].content
    reqs = []
    if "A risk management system shall be established" in text:
        reqs.append(
            {
                "statement": "The provider shall establish a risk management system.",
                "actor": "provider",
                "actor_explicit": False,
                "modality": "shall",
                "source_quote": "A risk management system shall be established",
                "references": [],
            }
        )
    if "the estimation and evaluation of the risks" in text:
        reqs.append(
            {
                "statement": "The provider shall estimate and evaluate the risks.",
                "actor": "provider",
                "actor_explicit": False,
                "modality": "shall",
                "source_quote": "the estimation and evaluation of the risks",
                "references": [],
            }
        )
    return json.dumps({"requirements": reqs})


def test_extraction_is_stored_idempotently_with_provenance(driver, version, tmp_path) -> None:
    first = run_extraction(version, SPEC, FakeProvider(respond=respond), tmp_path)
    stats = store_extraction_run(driver, DB, first)
    assert stats["new"] == 2
    second = run_extraction(version, SPEC, FakeProvider(responses=[]), tmp_path)
    assert store_extraction_run(driver, DB, second)["new"] == 0

    assert count(driver, "MATCH (r:Requirement) RETURN count(r)") == 2
    assert count(driver, "MATCH (r:ExtractionRun) RETURN count(r)") == 2
    records, _, _ = driver.execute_query(
        """
        MATCH (unit:Provision)-[:STATES]->(r:Requirement)-[:QUOTES]->(q:Provision)
        MATCH (r)-[:ACTOR_BASIS]->(basis:Provision)
        MATCH (r)-[:EXTRACTED_IN]->(run:ExtractionRun)
        WHERE r.source_quote STARTS WITH 'the estimation'
        RETURN unit.path AS unit, q.path AS quoted, basis.path AS basis,
               r.review_status AS status, r.model AS model, count(run) AS runs
        """,
        database_=DB,
    )
    assert dict(records[0]) == {
        "unit": "Art. 9(2)",
        "quoted": "Art. 9(2)(b)",
        "basis": "Art. 9(1)",
        "status": "proposed",
        "model": "fake-model",
        "runs": 2,
    }
    processed = count(driver, "MATCH (:ExtractionRun)-[e:PROCESSED]->() RETURN count(e)")
    assert processed == 2 * len(first.units)


def test_review_accept_edit_and_double_review(driver) -> None:
    queue = store.fetch_queue(driver, DB, "Test Act")
    assert [i.quoted_path for i in queue] == ["Art. 9(1)", "Art. 9(2)(b)"]
    accepted, to_edit = queue

    store.record_decision(driver, DB, accepted.uid, "accepted", "Test Reviewer")
    with pytest.raises(store.ReviewError):
        store.record_decision(driver, DB, accepted.uid, "rejected", "Test Reviewer")

    with pytest.raises(store.ReviewError, match="verbatim"):
        store.record_edit(
            driver,
            DB,
            to_edit,
            store.RequirementEdit(
                statement="x" * 20,
                actor="provider",
                actor_explicit=False,
                modality="shall",
                source_quote="not in the text",
            ),
            "Test Reviewer",
        )
    new_uid = store.record_edit(
        driver,
        DB,
        to_edit,
        store.RequirementEdit(
            statement="The provider shall estimate and evaluate the risks of the AI system.",
            actor="provider",
            actor_explicit=False,
            modality="shall",
            source_quote="the estimation and evaluation",
        ),
        "Test Reviewer",
        note="clarified object",
    )
    records, _, _ = driver.execute_query(
        """
        MATCH (new:Requirement {uid: $uid})-[:REVISES]->(orig:Requirement)
        MATCH (new)-[:QUOTES]->(q), (new)-[:ACTOR_BASIS]->(b)
        MATCH (orig)-[:REVIEWED]->(e:ReviewEvent)<-[:REVIEWED]-(new)
        RETURN new.extraction_method AS method, new.review_status AS new_status,
               orig.review_status AS orig_status, q.path AS quoted, e.decision AS decision,
               e.reviewer AS reviewer, e.note AS note, b.path AS basis
        """,
        uid=new_uid,
        database_=DB,
    )
    assert dict(records[0]) == {
        "method": "human",
        "new_status": "accepted",
        "orig_status": "superseded",
        "quoted": "Art. 9(2)(b)",
        "decision": "edited",
        "reviewer": "Test Reviewer",
        "note": "clarified object",
        "basis": "Art. 9(1)",
    }
    assert store.fetch_queue(driver, DB, "Test Act") == []
