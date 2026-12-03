from pathlib import Path

import pytest

from compliance_graph.parsing.consolidated import parse_document, parse_element
from compliance_graph.parsing.oj_adapter import adapt_oj, is_oj
from compliance_graph.sources.registry import ScopeItem

FIXTURE = Path(__file__).parent / "fixtures" / "oj_sample.xhtml"
CONSOLIDATED = Path(__file__).parent / "fixtures" / "consolidated_sample.xhtml"


@pytest.fixture(scope="module")
def root():
    tree = parse_document(FIXTURE.read_bytes())
    assert is_oj(tree)
    assert adapt_oj(tree) == []
    return tree


def test_consolidated_text_is_not_mistaken_for_oj() -> None:
    assert not is_oj(parse_document(CONSOLIDATED.read_bytes()))


def test_oj_paragraphs_points_and_nested_subpoints(root) -> None:
    art, issues = parse_element(root, ScopeItem("art_10"), "32024R1689")
    assert issues == []
    assert art.heading == "Data and data governance"
    assert [c.path for c in art.children] == ["Art. 10(1)", "Art. 10(2)"]
    par2 = art.children[1]
    assert par2.text.startswith("Those practices shall concern")
    assert [c.path for c in par2.children] == ["Art. 10(2)(a)", "Art. 10(2)(b)"]
    assert [c.path for c in par2.children[1].children] == [
        "Art. 10(2)(b)(i)",
        "Art. 10(2)(b)(ii)",
    ]
    assert par2.children[0].text == "the relevant design choices;"  # footnote ref removed
    assert par2.full_text.endswith("combination of data sets.")


def test_quoted_paragraphs_of_other_acts_are_left_alone(root) -> None:
    quoted = root.xpath('//*[@id="011.003"]')[0]
    assert quoted.get("class") is None


def test_oj_annex_list_with_three_cell_rows(root) -> None:
    annex, issues = parse_element(root, ScopeItem("anx_I"), "32024R1689")
    assert issues == []
    assert annex.heading == "List of Union harmonisation legislation"
    (part,) = annex.children
    assert part.label == "Section A"
    # Same ids and citations as the consolidated text's hanging-indent list
    assert [c.canonical_id for c in part.children] == ["anx_I.pt_1", "anx_I.pt_2"]
    assert [c.path for c in part.children] == ["Annex I, point 1", "Annex I, point 2"]
    assert part.children[1].text == "Regulation (EU) 2017/745 on medical devices;"
