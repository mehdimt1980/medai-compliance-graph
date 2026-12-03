from datetime import UTC, date, datetime

import pytest

from compliance_graph.config import get_settings
from compliance_graph.ingest import all_processed
from compliance_graph.legal.applicability import (
    ApplicationRule,
    RuleSet,
    covers,
    date_in_words,
    load_rules,
    rule_in_force,
    verify_rules,
)
from compliance_graph.parsing.model import (
    AmendmentMarker,
    ParsedProvision,
    ParsedRegulationVersion,
    sha256_text,
)
from compliance_graph.sources.registry import get_spec
from compliance_graph.versions import chain, diff_versions, short_title

AMENDING = "32026R1744"
TITLE = (
    "Regulation (EU) 2026/1744 of the European Parliament and of the Council of 8 July 2026 "
    "amending Regulation (EU) 2024/1689 (Digital Omnibus on AI) (Text with EEA relevance)"
)


def prov(cid: str, text: str, children=(), markers=(), kind="paragraph") -> ParsedProvision:
    children = list(children)
    full = "\n".join([text, *(c.full_text for c in children)]).strip()
    return ParsedProvision(
        canonical_id=cid,
        path=cid,
        kind=kind,
        text=text,
        full_text=full,
        text_sha256=sha256_text(full),
        amendment_markers=[AmendmentMarker(celex=AMENDING, action=a) for a in markers],
        children=children,
    )


def version(celex: str, day: str | None, provisions) -> ParsedRegulationVersion:
    return ParsedRegulationVersion(
        regulation_key="ai_act",
        short_name="AI Act",
        celex_base="32024R1689",
        celex=celex,
        kind="oj" if celex.startswith("3") else "consolidated",
        version_date=day,
        title=None,
        source_url="",
        cellar_url="",
        retrieved_at=datetime.now(UTC),
        raw_sha256="",
        parser_version="t",
        amending_acts=[{"celex": AMENDING, "title": TITLE, "date": None, "relation": "amends"}],
        scope=[],
        provisions=list(provisions),
    )


OLD = version(
    "32024R1689",
    "2024-07-12",
    [
        prov(
            "art_10",
            "",
            [prov("art_10.par_4", "Same text."), prov("art_10.par_5", "Old paragraph 5.")],
            kind="article",
        )
    ],
)
NEW = version(
    "02024R1689-20260727",
    "2026-07-27",
    [
        prov(
            "art_10",
            "",
            [
                prov("art_10.par_4", "Same text."),
                prov("art_10.par_6", "New 6.", markers=["INSERTED"]),
            ],
            markers=["DELETED"],
            kind="article",
        )
    ],
)


def test_diff_classifies_changes_and_explains_them() -> None:
    diff = diff_versions(OLD, NEW)
    by_id = {c.canonical_id: c for c in diff.changes}
    assert by_id["art_10.par_4"].change == "unchanged"
    assert by_id["art_10"].change == "changed" and not by_id["art_10"].own_text_changed
    assert by_id["art_10.par_6"].change == "added"
    assert by_id["art_10.par_6"].reasons == [
        "INSERTED by Regulation (EU) 2026/1744 (Digital Omnibus on AI)"
    ]
    removed = by_id["art_10.par_5"]
    assert removed.change == "removed"
    assert removed.reasons == ["DELETED by Regulation (EU) 2026/1744 (Digital Omnibus on AI)"]
    assert [c.canonical_id for c in diff.material()] == ["art_10.par_6", "art_10.par_5"]


def test_chain_orders_by_date_and_rejects_undated_or_mixed_versions() -> None:
    assert [v.celex for v in chain([NEW, OLD])] == ["32024R1689", "02024R1689-20260727"]
    with pytest.raises(ValueError, match="without a date"):
        chain([OLD, version("02024R1689-X", None, [])])
    other = OLD.model_copy(update={"celex_base": "32017R0745"})
    with pytest.raises(ValueError, match="same regulation"):
        chain([NEW, other])


def test_short_title() -> None:
    assert short_title(TITLE, AMENDING) == "Regulation (EU) 2026/1744 (Digital Omnibus on AI)"
    assert short_title(None, AMENDING) == AMENDING


def rule(**overrides) -> ApplicationRule:
    base = {
        "id": "R",
        "regulation": "ai_act",
        "version": "02024R1689-20260727",
        "provision": "art_113.pt_c.subpt_ii",
        "quote": "2 August 2028 as regards AI systems classified as high-risk pursuant to "
        "Article 6(1) and Annex I",
        "applies_from": "2028-08-02",
        "condition": "c",
        "condition_key": "art_6_1",
        "divisions": ["cpt_III.sct_2"],
        "except_provisions": ["art_6.par_5"],
    }
    return ApplicationRule.model_validate({**base, **overrides})


def test_date_in_words_and_coverage() -> None:
    assert date_in_words(date(2028, 8, 2)) == "2 August 2028"
    r = rule(divisions=["cpt_III.sct_1", "cpt_III.sct_2"])
    assert covers(r, "art_9.par_1", "cpt_III.sct_2")
    assert not covers(r, "art_6.par_5", "cpt_III.sct_1")
    assert not covers(r, "art_6.par_5.pt_a", "cpt_III.sct_1")
    assert covers(r, "art_6.par_1", "cpt_III.sct_1")
    assert not covers(r, "art_50.par_1", "cpt_IV")
    assert covers(rule(divisions=[]), "anything", None)


@pytest.fixture(scope="module")
def processed_versions() -> dict[str, ParsedRegulationVersion]:
    settings = get_settings()
    out = {}
    for key in ("ai_act", "mdr"):
        for v in all_processed(get_spec(key), settings.processed_dir):
            out[v.celex] = v
    if "32024R1689" not in out:
        pytest.skip("OJ text not processed")
    return out


def test_committed_rules_verify_against_the_stored_texts(processed_versions) -> None:
    rules = load_rules(get_settings().data_dir / "legal" / "application_rules.json")
    assert verify_rules(rules, processed_versions) == []
    assert rule_in_force(rules, "32024R1689", "art_6_1").applies_from == date(2027, 8, 2)
    assert rule_in_force(rules, "02024R1689-20260727", "art_6_1").applies_from == date(2028, 8, 2)


def test_wrong_quote_wrong_date_and_unknown_division_are_reported(processed_versions) -> None:
    bad = RuleSet(
        description="d",
        method="human-curated",
        rules=[
            rule(id="Q", quote="2 August 2028 for everyone"),
            rule(id="D", applies_from="2028-08-03"),
            rule(id="V", divisions=["cpt_XX"]),
        ],
    )
    problems = verify_rules(bad, processed_versions)
    assert any(p.startswith("Q: quote is not verbatim") for p in problems)
    assert any(p.startswith("D: 2028-08-03 is not stated") for p in problems)
    assert any(p.startswith("V: divisions") for p in problems)


def test_ai_act_versions_differ_exactly_where_the_omnibus_marks_changes(
    processed_versions,
) -> None:
    diff = diff_versions(
        processed_versions["32024R1689"], processed_versions["02024R1689-20260727"]
    )
    material = {c.canonical_id: c for c in diff.material()}
    assert material["art_10.par_5"].change == "removed"
    assert material["art_6.par_1a"].change == "added"
    assert material["art_11.par_1"].change == "changed"
    unexplained = [c.canonical_id for c in material.values() if not c.reasons]
    assert unexplained == ["anx_I.pt_20"]  # "." -> ";" because point 21 was appended
