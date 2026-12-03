"""Phase 2 end-to-end against a throwaway Neo4j: technical file, vector retrieval, evidence,
statuses and contradictions."""

import hashlib
import json
import math
import re
from pathlib import Path

import pytest

from compliance_graph.analysis.gaps import contradictions, requirement_statuses
from compliance_graph.evidence.candidates import (
    contradiction_candidates,
    embed_scope,
    evidence_candidates,
)
from compliance_graph.evidence.judging import (
    RunInfo,
    contradiction_task,
    evidence_links,
    evidence_task,
    store_contradictions,
    store_evidence,
)
from compliance_graph.extraction.extractor import run_extraction
from compliance_graph.graph.load import load_regulation_version
from compliance_graph.graph.product_load import load_technical_file as store_docs
from compliance_graph.graph.requirements import store_extraction_run
from compliance_graph.graph.schema import apply_schema
from compliance_graph.parsing.consolidated import parse_regulation
from compliance_graph.product.artifacts import ArtifactError
from compliance_graph.product.assessment import Assessment, resolve, store_assessment
from compliance_graph.product.documents import load_technical_file
from compliance_graph.providers.fake_provider import FakeProvider
from compliance_graph.sources.cellar import RawDocumentMeta
from compliance_graph.sources.registry import ImplicitActor, RegulationSpec, ScopeItem
from compliance_graph.tasks import run_tasks

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parent / "fixtures" / "consolidated_sample.xhtml"
DB = "neo4j"
SPEC = RegulationSpec(
    key="ai_act",
    celex_base="32024R1689",
    short_name="AI Act",
    scope=(ScopeItem("art_9"),),
    implicit_actor=ImplicitActor(actor="provider", basis="art_9.par_1"),
)


class HashEmbedder:
    """Deterministic 768-d bag-of-words embedding (word hashes), enough for retrieval tests."""

    name = "hash-768"

    def embed(self, texts: list[str], prefix: str = "query: ") -> list[list[float]]:
        out = []
        for text in texts:
            v = [0.0] * 768
            for word in re.findall(r"[a-z]+", text.lower()):
                v[int(hashlib.md5(word.encode()).hexdigest(), 16) % 768] += 1.0
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / norm for x in v])
        return out


DOCS = {
    "R_v1.md": (
        "R-1",
        "1.0",
        "2026-01-01",
        None,
        [
            ("Risk management", "A risk management system is established and maintained."),
            (
                "Post-market",
                "Post-market data on the estimation and evaluation of the risks is reviewed.",
            ),
        ],
    ),
    "R_v2.md": (
        "R-1",
        "1.1",
        "2026-06-01",
        "1.0",
        [
            ("Risk management", "A risk management system is established and maintained."),
        ],
    ),
    "P_v1.md": (
        "P-1",
        "1.0",
        "2026-01-01",
        None,
        [
            ("Intended purpose", "The software is not used for treatment decisions."),
        ],
    ),
    "U_v1.md": (
        "U-1",
        "1.0",
        "2026-01-01",
        None,
        [
            ("What it does", "Suggestions are used for treatment decisions by the physician."),
        ],
    ),
}


def write_docs(directory: Path) -> None:
    for name, (key, version, start, supersedes, sections) in DOCS.items():
        front = (
            f"synthetic: true\nproduct: TestProduct\ndoc_key: {key}\ntitle: {key}\n"
            f"doc_type: test\nversion: {version}\nvalid_from: {start}"
            + (f"\nsupersedes: {supersedes}" if supersedes else "")
        )
        body = "\n".join(f"## {i}. {h}\n{t}\n" for i, (h, t) in enumerate(sections, 1))
        (directory / name).write_text(f"---\n{front}\n---\n{body}", encoding="utf-8")


@pytest.fixture(scope="module")
def driver():
    testcontainers = pytest.importorskip("testcontainers.neo4j")
    try:
        container = testcontainers.Neo4jContainer("neo4j:5.26-community")
        container.start()
    except Exception as exc:
        pytest.skip(f"Docker/Neo4j not available: {exc}")
    try:
        drv = container.get_driver()
        yield drv
        drv.close()
    finally:
        container.stop()


def extract_answer(system: str, messages) -> str:
    text = messages[0].content
    quotes = [
        "A risk management system shall be established",
        "the estimation and evaluation of the risks",
        "the identification and analysis of the known risks",
    ]
    reqs = [
        {
            "statement": f"The provider shall ensure: {q}.",
            "actor": "provider",
            "actor_explicit": False,
            "modality": "shall",
            "source_quote": q,
            "references": [],
        }
        for q in quotes
        if q in text
    ]
    return json.dumps({"requirements": reqs})


def evidence_answer(system: str, messages) -> str:
    user = messages[0].content
    requirement = user.split("CANDIDATE SECTIONS")[0]  # judge on the requirement only
    labels = re.findall(r"^\[(S\d+)\] (\S+ v\S+ §\d+) — ([^\n]+)\n<<<\n([^\n]+)", user, re.M)
    judgements = []
    for label, _, _, text in labels:
        verdict, quote = "none", None
        if "system shall be established" in requirement and "is established" in text:
            verdict, quote = "full", "A risk management system is established"
        if "estimation and evaluation" in requirement and text.startswith("Post-market"):
            verdict, quote = "full", "estimation and evaluation of the risks"
        judgements.append(
            {
                "section": label,
                "verdict": verdict,
                "quote": quote,
                "rationale": "test reason",
                "confidence": 0.9,
            }
        )
    return json.dumps({"judgements": judgements})


def contradiction_answer(system: str, messages) -> str:
    user = messages[0].content
    if "not used for treatment decisions" in user and "used for treatment decisions by" in user:
        a_first = user.index("not used for") < user.index("Suggestions are")
        qa, qb = "not used for treatment decisions", "used for treatment decisions by the physician"
        return json.dumps(
            {
                "contradicts": True,
                "quote_a": qa if a_first else qb,
                "quote_b": qb if a_first else qa,
                "rationale": "opposite uses",
                "confidence": 0.9,
            }
        )
    return json.dumps(
        {
            "contradicts": False,
            "quote_a": None,
            "quote_b": None,
            "rationale": "unrelated",
            "confidence": 0.9,
        }
    )


def test_phase2_pipeline(driver, tmp_path) -> None:
    apply_schema(driver, DB, 768)
    meta = RawDocumentMeta(
        celex="02024R1689-20260101",
        celex_base="32024R1689",
        title="t",
        source_url="u",
        cellar_url="c",
        content_type="application/xhtml+xml",
        retrieved_at="2026-12-03T00:00:00Z",
        sha256="0" * 64,
        amending_acts=[],
    )
    version, issues = parse_regulation(FIXTURE.read_bytes(), SPEC, meta)
    assert issues == []
    load_regulation_version(driver, DB, version)
    record = run_extraction(version, SPEC, FakeProvider(respond=extract_answer), tmp_path / "c")
    assert len(record.requirements) == 3
    store_extraction_run(driver, DB, record)

    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    write_docs(docs_dir)
    docs = load_technical_file(docs_dir)
    store_docs(driver, DB, docs)
    store_docs(driver, DB, docs)  # idempotent
    assessment = Assessment(
        id="ASM-T",
        synthetic=True,
        product="TestProduct",
        question="q",
        assumptions=["A1"],
        reasoning=[{"text": "t", "cites": ["ai_act:art_9.par_1", "section:P-1@1.0#1"]}],
        conclusion="c",
        applies_to={"actors": ["provider"], "modalities": ["shall"], "rationale": "r"},
        scope={"ai_act": ["art_9.par_1", "art_9.par_2"]},
    )
    cited_p, cited_s, scope = resolve(
        assessment, {"ai_act": version}, {s.id for d in docs for s in d.sections}
    )
    store_assessment(driver, DB, assessment, cited_p, cited_s, scope)

    embedder = HashEmbedder()
    assert embed_scope(driver, DB, "ASM-T", embedder) == {"requirements": 3, "sections": 5}
    assert embed_scope(driver, DB, "ASM-T", embedder) == {"requirements": 0, "sections": 0}

    candidates = evidence_candidates(driver, DB, "ASM-T", k=3)
    assert len(candidates) == 3 and all(len(c.sections) == 3 for c in candidates)
    tasks = [evidence_task(c, "TestProduct") for c in candidates]
    outcomes = run_tasks(tasks, FakeProvider(respond=evidence_answer), tmp_path / "c", "ev")
    assert all(o.error is None for o in outcomes)
    run = RunInfo(
        run_id="run-ev",
        task="evidence",
        provider="fake",
        model="fake-model",
        prompt_sha="p",
        git_rev="g",
        started_at="2026-12-03T00:00:00Z",
    )
    stats = store_evidence(driver, DB, run, outcomes, evidence_links(candidates, outcomes))
    # Unchanged sections of a superseded version are collapsed onto the current one, so Art. 9(1)
    # links only to R-1 v1.1 §1, and Art. 9(2)(b) to the section that exists only in v1.0.
    assert stats["new"] == stats["links"] == 2

    statuses = {s.quoted_path: s.status for s in requirement_statuses(driver, DB, "ASM-T")}
    assert statuses == {
        "Art. 9(1)": "covered",  # current R-1 v1.1 §1
        "Art. 9(2)(b)": "outdated",  # only in superseded R-1 v1.0 §2
        "Art. 9(2)(a)": "gap",
    }

    pairs = contradiction_candidates(driver, DB, per_section=3, min_score=0.0)
    assert all(p.a.id.split("@")[0] != p.b.id.split("@")[0] for p in pairs)
    assert not any("R-1@1.0" in p.key for p in pairs)  # superseded sections are not compared
    c_outcomes = run_tasks(
        [contradiction_task(p, "TestProduct") for p in pairs],
        FakeProvider(respond=contradiction_answer),
        tmp_path / "c",
        "contra",
    )
    run_c = run.model_copy(update={"run_id": "run-c", "task": "contradiction"})
    assert store_contradictions(driver, DB, run_c, c_outcomes)["contradictions"] == 1
    (found,) = contradictions(driver, DB, "TestProduct")
    assert {found.a_label, found.b_label} == {"P-1 v1.0 §1", "U-1 v1.0 §1"}


def test_temporal_queries(driver) -> None:
    """Runs after test_phase2_pipeline in the same database (module-scoped container)."""
    from datetime import date

    from compliance_graph.analysis.asof import versions_in_force
    from compliance_graph.graph.versions import link_versions
    from compliance_graph.parsing.model import sha256_text
    from compliance_graph.versions import diff_versions

    meta = RawDocumentMeta(
        celex="02024R1689-20260101",
        celex_base="32024R1689",
        title="t",
        source_url="u",
        cellar_url="c",
        content_type="application/xhtml+xml",
        retrieved_at="2026-12-03T00:00:00Z",
        sha256="0" * 64,
        amending_acts=[],
    )
    old, _ = parse_regulation(FIXTURE.read_bytes(), SPEC, meta)
    new = old.model_copy(deep=True)
    new.celex, new.version_date = "02024R1689-20270101", "2027-01-01"
    par1 = new.find("art_9.par_1")
    par1.text = par1.full_text = "A risk management system shall be established and audited."
    par1.text_sha256 = sha256_text(par1.full_text)
    load_regulation_version(driver, DB, new)
    stats = link_versions(driver, DB, [old, new], [diff_versions(old, new)])
    assert stats["versions"] == 2 and stats["next_version_edges"] > 0

    (in_2026,) = versions_in_force(driver, DB, date(2026, 6, 1))
    assert (in_2026.celex, in_2026.valid_to) == ("02024R1689-20260101", "2027-01-01")
    assert versions_in_force(driver, DB, date(2025, 1, 1)) == []
    records, _, _ = driver.execute_query(
        "MATCH (o:Provision {uid: $u})-[n:NEXT_VERSION]->(p) RETURN n.change AS c",
        u="02024R1689-20260101/art_9.par_1",
        database_=DB,
    )
    assert records[0]["c"] == "changed"

    # Evidence was judged on R-1 v1.1 §1 only (identical v1.0 text was collapsed in
    # retrieval) and carried over, so on 2026-03-01 (v1.0 current) Art. 9(1) is covered,
    # and Art. 9(2)(b) is covered by the then-current post-market section.
    statuses = {
        s.quoted_path: s.status
        for s in requirement_statuses(driver, DB, "ASM-T", as_of=date(2026, 3, 1))
    }
    assert statuses == {"Art. 9(1)": "covered", "Art. 9(2)(b)": "covered", "Art. 9(2)(a)": "gap"}
    before_any_document = requirement_statuses(driver, DB, "ASM-T", as_of=date(2025, 6, 1))
    assert {s.status for s in before_any_document} == {"gap"}


def test_semantic_search_returns_hits_with_their_graph_neighbourhood(driver, monkeypatch) -> None:
    """Runs after test_phase2_pipeline (embeddings and evidence links exist)."""
    from compliance_graph.tools import catalog

    monkeypatch.setattr(catalog, "_embedder", HashEmbedder())
    sections = catalog.call_tool(
        driver,
        DB,
        "semantic_search",
        {"query": "risk management system established and maintained", "scope": "sections"},
    )
    ids = [r["id"] for r in sections]
    # Identical text in R-1 v1.0 and v1.1 is one hit, shown as the current version.
    assert ids[0] == "R-1@1.1#1" and "R-1@1.0#1" not in ids
    assert sections[0]["current"] is True
    assert {e["provision"] for e in sections[0]["evidences"]} == {"AI Act Art. 9(1)"}
    old = next(r for r in sections if r["id"] == "R-1@1.0#2")
    assert old["current"] is False and old["superseded_by"] == "R-1 v1.1"

    reqs = catalog.call_tool(
        driver,
        DB,
        "semantic_search",
        {"query": "estimation and evaluation of the risks", "scope": "requirements", "limit": 3},
    )
    top = reqs[0]
    assert top["kind"] == "requirement" and top["canonical_id"] == "art_9.par_2.pt_b"
    assert top["found_by"] == ["vector", "fulltext"]
    assert [(e["id"], e["current"]) for e in top["evidence"]] == [("R-1@1.0#2", False)]

    both = catalog.call_tool(
        driver, DB, "semantic_search", {"query": "risk management system", "limit": 4}
    )
    assert {r["kind"] for r in both} == {"requirement", "section"}
    assert catalog.cited_ids(both) >= {r["id"] for r in both}

    only_text = catalog.call_tool(
        driver,
        DB,
        "semantic_search",
        {"query": "estimation evaluation risks", "mode": "fulltext", "scope": "requirements"},
    )
    assert only_text and all(r["found_by"] == ["fulltext"] for r in only_text)


def test_traceability_matrix_from_the_graph(driver, tmp_path) -> None:
    """Runs after test_phase2_pipeline: statuses, evidence and contradictions of ASM-T."""
    from datetime import date

    from openpyxl import load_workbook

    from compliance_graph.analysis.matrix import build_matrix, write_xlsx
    from compliance_graph.legal.applicability import load_rules

    rules = load_rules(Path(__file__).resolve().parents[1] / "data/legal/application_rules.json")
    matrix = build_matrix(driver, DB, "ASM-T", date(2026, 12, 3), rules, "test")
    rows = {r.provision: r for r in matrix.rows}
    assert {p: r.status for p, r in rows.items()} == {
        "Art. 9(1)": "covered",
        "Art. 9(2)(b)": "outdated",
        "Art. 9(2)(a)": "gap",
    }
    assert rows["Art. 9(1)"].evidence_current[0].startswith("R-1 v1.1 §1 (full)")
    assert rows["Art. 9(1)"].evidence_superseded == []  # identical text in v1.0 was not lost
    assert rows["Art. 9(2)(b)"].evidence_superseded[0].startswith("R-1 v1.0 §2 (full)")
    assert rows["Art. 9(1)"].source_url and rows["Art. 9(1)"].text_version
    assert any(not e.valid_on_date for e in matrix.evidence)
    assert len(matrix.contradictions) == 1 and matrix.product == "TestProduct"

    path = tmp_path / "m.xlsx"
    write_xlsx(matrix, path)
    assert load_workbook(path)["Traceability matrix"].max_row == 4


def test_a_replaced_dataset_version_makes_its_evidence_outdated(driver, tmp_path) -> None:
    """Runs after test_phase2_pipeline. R-1 §1 (Art. 9(1) evidence, identical in v1.0 and v1.1)
    reports results for dataset v1; v2 is released on 2026-07-01."""
    import json
    from datetime import date

    from compliance_graph.analysis.matrix import build_matrix
    from compliance_graph.graph.product_load import load_artifacts
    from compliance_graph.legal.applicability import load_rules
    from compliance_graph.product.artifacts import load_registry
    from compliance_graph.tools.catalog import call_tool

    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    write_docs(docs_dir)
    docs = load_technical_file(docs_dir)
    registry = tmp_path / "artifacts.json"
    registry.write_text(
        json.dumps(
            {
                "synthetic": True,
                "product": "TestProduct",
                "artifacts": [
                    {"kind": "dataset", "key": "set", "version": "1", "released": "2026-01-01"},
                    {
                        "kind": "dataset",
                        "key": "set",
                        "version": "2",
                        "released": "2026-07-01",
                        "supersedes": "1",
                    },
                ],
                "described_by": [{"artifact": "dataset:set@1", "sections": ["R-1@1.1#1"]}],
            }
        ),
        encoding="utf-8",
    )
    artifacts = load_registry(registry, docs)
    assert load_artifacts(driver, DB, "TestProduct", artifacts) == {
        "artifacts": 2,
        "described_sections": 2,  # carried over to the identical R-1 v1.0 §1
    }

    def status(day=None):
        return {s.quoted_path: s.status for s in requirement_statuses(driver, DB, "ASM-T", day)}

    assert status()["Art. 9(1)"] == "outdated"
    assert status(date(2026, 6, 15))["Art. 9(1)"] == "covered"  # before the release
    stale = next(
        s for s in requirement_statuses(driver, DB, "ASM-T") if s.quoted_path == "Art. 9(1)"
    )
    assert stale.evidence[0].stale == ["dataset set v1 (superseded 2026-07-01 by v2)"]

    rows = call_tool(
        driver, DB, "artifact_versions", {"product": "TestProduct", "as_of": "2026-06-15"}
    )
    assert [(r["version"], r["current_on_date"]) for r in rows] == [("1", True), ("2", False)]
    assert {d["id"] for d in rows[0]["described_by"]} == {"R-1@1.1#1", "R-1@1.0#1"}

    rules = load_rules(Path(__file__).resolve().parents[1] / "data/legal/application_rules.json")
    matrix = build_matrix(driver, DB, "ASM-T", date(2026, 12, 3), rules, "test")
    row = next(r for r in matrix.rows if r.provision == "Art. 9(1)")
    assert row.status == "outdated" and row.evidence_current == []
    assert "stale: describes dataset set v1" in row.evidence_superseded[0]

    # Reloading a registry without the description removes the link: the file is the source.
    registry.write_text(registry.read_text().replace('"sections": ["R-1@1.1#1"]', '"sections": []'))
    with pytest.raises(ArtifactError):
        load_registry(registry, docs)  # an empty description is refused, not silently ignored
    no_links = [a.model_copy(update={"described_by": {}}) for a in artifacts]
    load_artifacts(driver, DB, "TestProduct", no_links)
    assert status()["Art. 9(1)"] == "covered"


def test_a_second_product_never_counts_as_evidence(driver) -> None:
    """Runs after test_phase2_pipeline. Another product's sections, even with identical text and
    an evidence link, must not change ASM-T's statuses, matrix or contradiction pairs."""
    from datetime import date

    from compliance_graph.graph.product_load import ProductLoadError
    from compliance_graph.parsing.model import sha256_text
    from compliance_graph.product.documents import ProductDocument, ProductSection

    def document(product: str, key: str) -> ProductDocument:
        text = "Suggestions are not used for treatment decisions by anyone."
        return ProductDocument(
            id=f"{key}@1.0",
            product=product,
            doc_key=key,
            title="Other",
            doc_type="test",
            version="1.0",
            valid_from=date(2026, 1, 1),
            source_path="x.md",
            sha256="0" * 64,
            synthetic=False,
            sections=[
                ProductSection(
                    id=f"{key}@1.0#1",
                    label=f"{key} v1.0 §1",
                    number="1",
                    heading="Purpose",
                    text=text,
                    text_sha256=sha256_text(text),
                    source_location="p. 1",
                )
            ],
        )

    before = {s.uid: s.status for s in requirement_statuses(driver, DB, "ASM-T")}
    store_docs(driver, DB, [document("OtherProduct", "O-1")])
    with pytest.raises(ProductLoadError, match=r"R-1@1\.0"):
        store_docs(driver, DB, [document("OtherProduct", "R-1")])  # id of TestProduct's doc
    gap = next(uid for uid, status in before.items() if status == "gap")
    driver.execute_query(
        "MATCH (s:Section {id: 'O-1@1.0#1'}), (r:Requirement {uid: $uid}) "
        "CREATE (s)-[:EVIDENCES {strength: 'full', status: 'accepted'}]->(r)",
        uid=gap,
        database_=DB,
    )
    assert {s.uid: s.status for s in requirement_statuses(driver, DB, "ASM-T")} == before

    # O-1's text is close to TestProduct's U-1 §1, so unscoped retrieval would pair them.
    assert embed_scope(driver, DB, "ASM-T", HashEmbedder()) == {"requirements": 0, "sections": 1}
    pairs = contradiction_candidates(driver, DB, per_section=5, min_score=0.0)
    assert pairs and not any("O-1" in p.key for p in pairs)
    candidates = evidence_candidates(driver, DB, "ASM-T", k=10)
    assert not any(c.id.startswith("O-1") for r in candidates for c in r.sections)

    from compliance_graph.analysis.matrix import build_matrix
    from compliance_graph.legal.applicability import load_rules

    rules = load_rules(Path(__file__).resolve().parents[1] / "data/legal/application_rules.json")
    matrix = build_matrix(driver, DB, "ASM-T", date(2026, 12, 3), rules, "test")
    assert not any(e.section_id.startswith("O-1") for e in matrix.evidence)

    records, _, _ = driver.execute_query(
        "MATCH (p:Product {name: 'OtherProduct'}) RETURN p.synthetic AS synthetic", database_=DB
    )
    assert records[0]["synthetic"] is False
    section = driver.execute_query(
        "MATCH (s:Section {id: 'O-1@1.0#1'}) RETURN s.source_location AS loc", database_=DB
    ).records[0]
    assert section["loc"] == "p. 1"


def test_read_guard_holds_even_without_the_static_layer(driver, monkeypatch) -> None:
    """Layers 2 (EXPLAIN must say read) and 3 (read transaction) stop writes on their own."""
    from compliance_graph.tools import guard

    monkeypatch.setattr(guard, "static_check", lambda query: None)
    before = count(driver, "MATCH (n) RETURN count(n)")
    with pytest.raises(guard.CypherRejectedError, match="not read"):
        guard.run_read_query(driver, DB, "CREATE (:Intruder) RETURN 1")
    with pytest.raises(guard.CypherRejectedError, match="not read"):
        guard.run_read_query(driver, DB, "MATCH (n:Requirement) DETACH DELETE n")
    assert count(driver, "MATCH (n) RETURN count(n)") == before
    rows = guard.run_read_query(driver, DB, "MATCH (r:Requirement) RETURN count(r) AS n")
    assert rows == [{"n": count(driver, "MATCH (r:Requirement) RETURN count(r)")}]


def count(driver, query: str) -> int:
    records, _, _ = driver.execute_query(query, database_=DB)
    return records[0][0]
