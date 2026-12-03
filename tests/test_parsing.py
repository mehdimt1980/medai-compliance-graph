from datetime import UTC, datetime
from pathlib import Path

import pytest

from compliance_graph.parsing.consolidated import (
    ParseError,
    parse_document,
    parse_element,
    parse_regulation,
)
from compliance_graph.parsing.model import ParsedProvision
from compliance_graph.sources.cellar import RawDocumentMeta
from compliance_graph.sources.registry import RegulationSpec, ScopeItem

FIXTURE = Path(__file__).parent / "fixtures" / "consolidated_sample.xhtml"
BASE = "32024R1689"


@pytest.fixture(scope="module")
def root():
    return parse_document(FIXTURE.read_bytes())


def parse(root, element_id: str, include: tuple[str, ...] = ()) -> ParsedProvision:
    provision, issues = parse_element(root, ScopeItem(element_id, include), BASE)
    assert issues == []
    return provision


def ids(provision: ParsedProvision) -> list[str]:
    return [c.canonical_id for c in provision.children]


def test_article_paragraphs_and_points_keep_their_numbering(root) -> None:
    art = parse(root, "art_9")
    assert art.heading == "Risk management system"
    assert ids(art) == ["art_9.par_1", "art_9.par_2", "art_9.par_3"]
    par2 = art.children[1]
    assert par2.path == "Art. 9(2)"
    assert [c.path for c in par2.children] == ["Art. 9(2)(a)", "Art. 9(2)(b)"]
    assert [c.label for c in par2.children] == ["(a)", "(b)"]


def test_flat_subparagraphs_and_points_belong_to_the_preceding_paragraph(root) -> None:
    par3 = parse(root, "art_9").children[2]
    assert ids(par3) == ["art_9.par_3.pt_a", "art_9.par_3.pt_b"]
    assert par3.full_text.splitlines() == [
        "The risk management measures shall be such that the residual risk is judged to be "
        "acceptable.",
        "In identifying the most appropriate measures, the following shall be ensured:",
        "(a) elimination or reduction of risks;",
        "(b) provision of information required pursuant to Article 13.",
        "Due consideration shall be given to the technical knowledge of the deployer.",
    ]


def test_footnote_references_are_removed_from_text(root) -> None:
    point = parse(root, "art_9").children[2].children[1]
    assert point.text == "provision of information required pursuant to Article 13."


def test_deleted_paragraph_is_an_accepted_gap_and_amendments_are_recorded(root) -> None:
    art = parse(root, "art_10")
    assert ids(art) == ["art_10.par_1", "art_10.par_2", "art_10.par_4"]
    par2, par4 = art.children[1], art.children[2]
    assert par2.amendment_markers == []  # the deletion is not attributed to paragraph 2
    assert "32026R1744:DELETED" in [m.as_str() for m in art.amendment_markers]
    assert [m.as_str() for m in par4.amendment_markers] == ["32026R1744:REPLACED"]
    assert art.children[0].amendment_markers == []


def test_points_directly_under_an_article_and_subpoints(root) -> None:
    art = parse(root, "art_113")
    assert art.text.startswith("This Regulation shall enter into force")
    assert "Official Journal of the European Union." in art.text
    point_b = art.children[1]
    assert point_b.path == "Art. 113, point (b)"
    assert [c.path for c in point_b.children] == [
        "Art. 113, point (b)(i)",
        "Art. 113, point (b)(ii)",
    ]
    assert [c.kind for c in point_b.children] == ["subpoint", "subpoint"]
    assert {m.celex for m in point_b.children[1].amendment_markers} == {"32026R1744"}
    assert art.children[0].amendment_markers == []


def test_annex_chapters_sections_and_nested_tables(root) -> None:
    annex = parse(root, "anx_I")
    assert annex.heading == "GENERAL SAFETY AND PERFORMANCE REQUIREMENTS"
    assert ids(annex) == ["anx_I.ch_I", "anx_I.ch_II"]
    ch1, ch2 = annex.children
    assert ch1.heading == "GENERAL REQUIREMENTS"
    assert [c.path for c in ch1.children] == ["Annex I §1", "Annex I §2"]
    assert [c.path for c in ch1.children[1].children] == ["Annex I §2(a)", "Annex I §2(b)"]
    sec4 = ch2.children[1]
    assert sec4.text == "Electronic programmable systems"
    assert [c.path for c in sec4.children] == ["Annex I §4.1", "Annex I §4.2"]


def test_numbered_heading_opens_a_section_and_flat_items_attach_by_number(root) -> None:
    sec3 = parse(root, "anx_I").children[1].children[0]
    assert (sec3.canonical_id, sec3.heading) == (
        "anx_I.sec_3",
        "Chemical, physical and biological properties",
    )
    sub = sec3.children[0]
    assert sub.path == "Annex I §3.1"
    assert [c.path for c in sub.children] == ["Annex I §3.1(a)", "Annex I §3.1(b)"]


def test_inline_numbered_list_with_lettered_sections(root) -> None:
    annex = parse(root, "anx_II")
    assert ids(annex) == ["anx_II.part_A", "anx_II.part_B"]
    part_a, part_b = annex.children
    assert [c.path for c in part_a.children] == ["Annex II, point 2", "Annex II, point 3"]
    assert part_a.children[1].text == "Regulation (EU) 2017/745 on medical devices;"
    assert [c.canonical_id for c in part_b.children] == ["anx_II.pt_4"]


def test_grid_sections_in_annex(root) -> None:
    annex = parse(root, "anx_IV")
    assert annex.heading == "Technical documentation referred to in Article 11(1)"
    assert [c.path for c in annex.children] == ["Annex IV §1", "Annex IV §2"]
    assert annex.children[0].children[0].path == "Annex IV §1(a)"


def test_include_filter_keeps_ancestors_as_partial(root) -> None:
    annex = parse(root, "anx_I", include=("anx_I.ch_I", "anx_I.sec_4"))
    ch1, ch2 = annex.children
    assert annex.partial and ch2.partial and not ch1.partial
    assert ids(ch2) == ["anx_I.sec_4"]
    assert "Particular attention" not in annex.full_text


def test_numbering_gap_and_duplicate_are_reported(root) -> None:
    _, issues = parse_element(root, ScopeItem("art_77"), BASE)
    assert any("numbering jumps to '3.'" in i for i in issues)
    assert any("duplicate provision id art_77.par_3" in i for i in issues)


def test_title_must_match_element_id(root) -> None:
    _, issues = parse_element(root, ScopeItem("art_78"), BASE)
    assert issues == ["art_78: title does not read 'Article 78'"]


def test_full_text_hash_and_walk(root) -> None:
    art = parse(root, "art_9")
    assert len(art.text_sha256) == 64
    assert [p.canonical_id for p in art.walk()][:3] == ["art_9", "art_9.par_1", "art_9.par_2"]


def test_parse_regulation_records_provenance() -> None:
    spec = RegulationSpec("test", BASE, "Test Act", (ScopeItem("art_9"), ScopeItem("anx_IV")))
    meta = RawDocumentMeta(
        celex="02024R1689-20260101",
        celex_base=BASE,
        title="Test title",
        source_url="https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:02024R1689-20260101",
        cellar_url="http://publications.europa.eu/resource/cellar/x/DOC_1",
        content_type="application/xhtml+xml",
        retrieved_at=datetime(2026, 12, 3, tzinfo=UTC),
        sha256="0" * 64,
        amending_acts=[],
    )
    parsed, issues = parse_regulation(FIXTURE.read_bytes(), spec, meta)
    assert issues == []
    assert parsed.kind == "consolidated"
    assert parsed.version_date == "2026-01-01"
    assert parsed.disclaimer.startswith("This text is meant purely as a documentation tool")
    assert parsed.find("art_9.par_2.pt_b").path == "Art. 9(2)(b)"


def test_missing_scope_element_fails_loudly(root) -> None:
    with pytest.raises(ParseError):
        parse_element(root, ScopeItem("art_999"), BASE)
