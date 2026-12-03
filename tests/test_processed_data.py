"""Structural checks on the committed parse of the real regulations (data/processed/)."""

from collections import Counter

import pytest

from compliance_graph.config import get_settings
from compliance_graph.ingest import latest_processed, load_processed
from compliance_graph.parsing.model import ParsedRegulationVersion, sha256_text
from compliance_graph.sources.registry import get_spec


def _load(key: str) -> ParsedRegulationVersion:
    processed_dir = get_settings().processed_dir
    celex = latest_processed(get_spec(key), processed_dir)
    if celex is None:
        pytest.skip(f"no processed JSON for {key}")
    return load_processed(processed_dir, celex)


@pytest.fixture(scope="module")
def ai_act() -> ParsedRegulationVersion:
    return _load("ai_act")


@pytest.fixture(scope="module")
def mdr() -> ParsedRegulationVersion:
    return _load("mdr")


def labels(version: ParsedRegulationVersion, canonical_id: str) -> list[str | None]:
    return [c.label for c in version.find(canonical_id).children]


@pytest.mark.parametrize("key", ["ai_act", "mdr"])
def test_ids_are_unique_and_hashes_match(key: str) -> None:
    version = _load(key)
    counts = Counter(p.canonical_id for p in version.walk())
    assert [cid for cid, n in counts.items() if n > 1] == []
    for p in version.walk():
        assert p.text_sha256 == sha256_text(p.full_text)
        assert p.full_text.strip(), p.path


def test_ai_act_article_9_numbering(ai_act: ParsedRegulationVersion) -> None:
    assert labels(ai_act, "art_9") == [f"{n}." for n in range(1, 11)]
    assert labels(ai_act, "art_9.par_2") == ["(a)", "(b)", "(c)", "(d)"]
    assert labels(ai_act, "art_9.par_5") == ["(a)", "(b)", "(c)"]


def test_ai_act_article_10_records_deleted_paragraph(ai_act: ParsedRegulationVersion) -> None:
    assert labels(ai_act, "art_10") == ["1.", "2.", "3.", "4.", "6."]
    assert "DELETED" in {m.action for m in ai_act.find("art_10").amendment_markers}
    assert ai_act.find("art_10.par_4").amendment_markers == []


def test_ai_act_scope_and_annexes(ai_act: ParsedRegulationVersion) -> None:
    top = [p.canonical_id for p in ai_act.provisions]
    assert top == [
        "art_3",
        "art_6",
        *(f"art_{n}" for n in range(9, 16)),
        "art_16",
        "art_17",
        "art_113",
        "anx_I",
        "anx_IV",
    ]
    assert labels(ai_act, "anx_I") == ["Section A", "Section B"]
    assert ai_act.find("anx_I.pt_11").text.startswith("Regulation (EU) 2017/745")
    assert labels(ai_act, "anx_IV")[:3] == ["1.", "2.", "3."]


def test_implicit_actor_bases_exist(ai_act: ParsedRegulationVersion, mdr) -> None:
    assert ai_act.find("art_16.pt_a").text.startswith("ensure that their high-risk AI systems")
    assert "manufacturers shall ensure" in mdr.find("art_10.par_1").text


def test_mdr_annex_i_scope(mdr: ParsedRegulationVersion) -> None:
    assert labels(mdr, "anx_I") == ["CHAPTER I", "CHAPTER II"]
    assert labels(mdr, "anx_I.ch_I") == [f"{n}." for n in range(1, 10)]
    assert labels(mdr, "anx_I.ch_II") == ["17."]
    assert labels(mdr, "anx_I.sec_17") == ["17.1.", "17.2.", "17.3.", "17.4."]
    assert mdr.find("anx_I").partial and not mdr.find("anx_I.ch_I").partial


def test_mdr_annex_ii_sections(mdr: ParsedRegulationVersion) -> None:
    assert labels(mdr, "anx_II") == ["1.", "2.", "3.", "4.", "5.", "6."]
    assert labels(mdr, "anx_II.sec_1") == ["1.1.", "1.2."]
    assert labels(mdr, "anx_II.sec_6") == ["6.1.", "6.2."]


def test_articles_record_their_official_division(ai_act: ParsedRegulationVersion) -> None:
    assert ai_act.find("art_6").division == "cpt_III.sct_1"
    assert {ai_act.find(f"art_{n}").division for n in range(9, 16)} == {"cpt_III.sct_2"}
    assert ai_act.find("art_17").division == "cpt_III.sct_3"
    assert ai_act.find("anx_IV").division is None
