import json
from pathlib import Path

import pytest

from compliance_graph.extraction.extractor import run_extraction
from compliance_graph.extraction.quotes import narrowest_provision, quote_problems
from compliance_graph.extraction.schema import ExtractionResult, requirement_uid
from compliance_graph.extraction.units import extraction_units
from compliance_graph.parsing.consolidated import parse_regulation
from compliance_graph.providers.fake_provider import FakeProvider
from compliance_graph.sources.cellar import RawDocumentMeta
from compliance_graph.sources.registry import ImplicitActor, RegulationSpec, ScopeItem

FIXTURE = Path(__file__).parent / "fixtures" / "consolidated_sample.xhtml"
SPEC = RegulationSpec(
    key="test",
    celex_base="32024R1689",
    short_name="Test Act",
    scope=(
        ScopeItem("art_9"),
        ScopeItem("art_113", extract=False),
        ScopeItem("anx_I"),
        ScopeItem("anx_IV"),
    ),
    implicit_actor=ImplicitActor(actor="provider", basis="art_9.par_1"),
)


@pytest.fixture(scope="module")
def version():
    meta = RawDocumentMeta(
        celex="02024R1689-20260101",
        celex_base="32024R1689",
        title=None,
        source_url="https://eur-lex.europa.eu/x",
        cellar_url="http://publications.europa.eu/x",
        content_type="application/xhtml+xml",
        retrieved_at="2026-12-03T00:00:00Z",
        sha256="0" * 64,
        amending_acts=[],
    )
    parsed, issues = parse_regulation(FIXTURE.read_bytes(), SPEC, meta)
    assert issues == []
    return parsed


def answer(*reqs: dict) -> str:
    return json.dumps({"requirements": list(reqs)})


def req(quote: str, **overrides) -> dict:
    base = {
        "statement": "The provider shall do what the quoted text requires.",
        "actor": "provider",
        "actor_explicit": False,
        "modality": "shall",
        "source_quote": quote,
        "references": [],
    }
    return {**base, **overrides}


def test_units_cover_paragraphs_leaf_sections_and_skip_non_extract_items(version) -> None:
    paths = [u.path for u in extraction_units(version, SPEC)]
    assert paths == [
        "Art. 9(1)",
        "Art. 9(2)",
        "Art. 9(3)",
        "Annex I §1",
        "Annex I §2",
        # §3 and §4 only carry headings, so they yield no unit of their own.
        "Annex I §3.1",
        "Annex I §4.1",
        "Annex I §4.2",
        "Annex IV §1",
        "Annex IV §2",
    ]


def test_unit_context_carries_headings_and_intro_text(version) -> None:
    unit = next(u for u in extraction_units(version, SPEC) if u.path == "Annex IV §1")
    assert "Annex IV — Technical documentation referred to in Article 11(1)" in unit.context
    assert "shall contain at least the following information" in unit.context
    assert unit.text.startswith("A general description of the AI system including:")


def test_quote_must_be_verbatim_and_hints_explain_near_misses() -> None:
    text = "Data sets shall be relevant and ‘representative’."
    result = ExtractionResult.model_validate(
        {
            "requirements": [
                req("data sets shall be relevant"),
                req("Data sets shall be relevant and 'representative'"),
                req("Data sets shall be relevant and ‘representative’"),
            ]
        }
    )
    problems = quote_problems(result, text, "u")
    assert len(problems) == 2
    assert "ignoring case" in problems[0]
    assert "typographic" in problems[1]


def test_duplicate_quote_actor_modality_is_rejected() -> None:
    result = ExtractionResult.model_validate(
        {"requirements": [req("shall be relevant"), req("shall be relevant", statement="x" * 12)]}
    )
    assert any("same source_quote" in p for p in quote_problems(result, "shall be relevant", "u"))


def test_narrowest_provision_is_the_point_that_contains_the_quote(version) -> None:
    par2 = version.find("art_9.par_2")
    assert narrowest_provision("the estimation and evaluation", par2).path == "Art. 9(2)(b)"
    assert narrowest_provision("It shall comprise the following steps", par2).path == "Art. 9(2)"


def test_extraction_retries_with_feedback_then_stores_provenance(version, tmp_path) -> None:
    good = "A risk management system shall be established"
    provider = FakeProvider(
        responses=[answer(req("A risk management system must be established")), answer(req(good))]
    )
    record = run_extraction(version, SPEC, provider, tmp_path, max_retries=1, only=["art_9.par_1"])
    (unit,) = record.units
    assert unit.error is None and unit.attempts == 2
    assert (unit.first_attempt_quotes, unit.first_attempt_verbatim) == (1, 0)
    (stored,) = unit.requirements
    assert stored.quoted_path == "Art. 9(1)"
    assert stored.quote_start == 0 and stored.quote_end == len(good)
    assert stored.actor_basis_uid == "02024R1689-20260101/art_9.par_1"
    retry_message = provider.calls[1][1][-1].content
    assert "not a verbatim substring" in retry_message


def test_extraction_fails_loudly_after_retries(version, tmp_path) -> None:
    provider = FakeProvider(responses=[answer(req("invented text")), answer(req("still invented"))])
    record = run_extraction(version, SPEC, provider, tmp_path, max_retries=1, only=["art_9.par_1"])
    assert record.failures and "not a verbatim substring" in record.failures[0].error
    assert record.requirements == []


def test_rerun_uses_cache_and_yields_identical_uids(version, tmp_path) -> None:
    quote = "the identification and analysis of the known risks"

    def respond(system: str, messages) -> str:
        return answer(req(quote)) if quote in messages[0].content else answer()

    first = run_extraction(version, SPEC, FakeProvider(respond=respond), tmp_path)
    second = run_extraction(version, SPEC, FakeProvider(responses=[]), tmp_path)
    assert all(u.cached for u in second.units)
    assert [r.uid for r in first.requirements] == [r.uid for r in second.requirements]
    assert len(first.requirements) == 1
    assert first.requirements[0].quoted_path == "Art. 9(2)(a)"


def test_requirement_uid_ignores_whitespace_and_case_of_quote() -> None:
    a = requirement_uid("u", "Shall  be relevant", "provider", "shall")
    assert a == requirement_uid("u", "shall be relevant", "provider", "shall")
    assert a != requirement_uid("u", "shall be relevant", "deployer", "shall")


def test_runs_started_in_the_same_second_get_distinct_ids(version, tmp_path) -> None:
    provider = FakeProvider(respond=lambda s, m: answer())
    first = run_extraction(version, SPEC, provider, tmp_path, only=["art_9.par_1"])
    second = run_extraction(version, SPEC, provider, tmp_path, only=["art_9.par_1"])
    assert first.run_id != second.run_id
