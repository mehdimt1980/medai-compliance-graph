import re
from datetime import UTC, datetime

import pytest

from compliance_graph.config import get_settings
from compliance_graph.evaluation.embeddings import cosine
from compliance_graph.evaluation.gold import GoldProvision, GoldRequirement, GoldSet, load_gold_set
from compliance_graph.evaluation.matching import (
    Calibration,
    CalibrationPair,
    calibrate,
    load_pairs,
    match_pairs,
)
from compliance_graph.evaluation.metrics import evaluate_provision, totals
from compliance_graph.evaluation.report import render_report
from compliance_graph.extraction.extractor import (
    ExtractionRunRecord,
    StoredRequirement,
    UnitOutcome,
)
from compliance_graph.ingest import latest_processed, load_processed
from compliance_graph.parsing.model import ParsedProvision, ParsedRegulationVersion
from compliance_graph.sources.registry import get_spec


class BagOfWords:
    """Deterministic stand-in for the sentence embedder."""

    name = "bag-of-words"

    def embed(self, texts: list[str], prefix: str = "query: ") -> list[list[float]]:
        vocab = sorted({w for t in texts for w in re.findall(r"[a-z]+", t.lower())})
        return [[t.lower().split().count(w) + 0.0 for w in vocab] for t in texts]


def test_cosine() -> None:
    assert cosine([1, 0], [1, 0]) == pytest.approx(1.0)
    assert cosine([1, 0], [0, 1]) == pytest.approx(0.0)
    assert cosine([0, 0], [1, 1]) == 0.0


def test_matching_is_optimal_one_to_one_and_respects_threshold() -> None:
    scores = [[0.95, 0.90], [0.93, 0.50]]
    # Greedy would take (0, 0) and leave gold 1 unmatched; the optimal assignment finds two.
    matches = match_pairs(scores, threshold=0.8)
    assert [(m.gold, m.pred) for m in matches] == [(0, 1), (1, 0)]
    assert [(m.gold, m.pred) for m in match_pairs(scores, threshold=0.94)] == [(0, 0)]
    assert match_pairs(scores, threshold=0.99) == []
    assert match_pairs([[0.9], [0.95]], threshold=0.8) == [match_pairs([[0.9], [0.95]], 0.8)[0]]
    assert [m.gold for m in match_pairs([[0.9], [0.95]], threshold=0.8)] == [1]


def test_calibration_separates_toy_pairs() -> None:
    pairs = [
        CalibrationPair(
            a="keep the documentation up to date", b="keep documentation up to date", same=True
        ),
        CalibrationPair(
            a="inform users of residual risks", b="inform the users of residual risks", same=True
        ),
        CalibrationPair(
            a="keep the documentation up to date", b="inform users of residual risks", same=False
        ),
    ]
    result = calibrate(pairs, BagOfWords())
    assert result.f1 == 1.0
    assert result.max_negative_score < result.threshold <= result.min_positive_score


# --- the committed gold files -------------------------------------------------------------


@pytest.fixture(scope="module")
def gold() -> GoldSet:
    return load_gold_set(get_settings().evals_dir / "gold")


@pytest.fixture(scope="module")
def versions() -> dict[str, ParsedRegulationVersion]:
    settings = get_settings()
    out = {}
    for key in ("ai_act", "mdr"):
        celex = latest_processed(get_spec(key), settings.processed_dir)
        if celex is None:
            pytest.skip("processed data missing")
        out[key] = load_processed(settings.processed_dir, celex)
    return out


def test_gold_has_12_provisions_6_per_regulation(gold: GoldSet) -> None:
    regs = [p.regulation for p in gold.provisions]
    assert len(regs) == 12 and regs.count("ai_act") == 6 and regs.count("mdr") == 6
    assert len({(p.regulation, p.canonical_id) for p in gold.provisions}) == 12


def test_gold_quotes_are_verbatim_and_paths_match(gold: GoldSet, versions) -> None:
    for p in gold.provisions:
        provision = versions[p.regulation].find(p.canonical_id)
        assert provision.path == p.path
        for r in p.requirements:
            assert r.source_quote in provision.full_text, (p.path, r.source_quote)
        quotes = [r.source_quote for r in p.requirements]
        assert len(quotes) == len(set(quotes)), p.path


def test_calibration_pairs_are_balanced() -> None:
    pairs = load_pairs(get_settings().evals_dir / "gold")
    assert sum(p.same for p in pairs) >= 20 and sum(not p.same for p in pairs) >= 20


# --- metrics on a synthetic run -----------------------------------------------------------


def _version() -> ParsedRegulationVersion:
    text = "Data sets shall be relevant. Providers shall keep logs. Providers may delete logs."
    provision = ParsedProvision(
        canonical_id="art_1.par_1", path="Art. 1(1)", kind="paragraph", text=text, full_text=text
    )
    return ParsedRegulationVersion(
        regulation_key="ai_act",
        short_name="AI Act",
        celex_base="32024R1689",
        celex="0X",
        kind="consolidated",
        version_date=None,
        title=None,
        source_url="",
        cellar_url="",
        retrieved_at=datetime.now(UTC),
        raw_sha256="",
        parser_version="t",
        amending_acts=[],
        scope=[],
        provisions=[provision],
    )


def _pred(statement: str, quote: str, text: str, actor="provider", modality="shall"):
    start = text.find(quote)
    return StoredRequirement(
        uid=statement,
        unit_uid="0X/art_1.par_1",
        provision_uid="0X/art_1.par_1",
        quoted_provision_uid="0X/art_1.par_1",
        path="Art. 1(1)",
        quoted_path="Art. 1(1)",
        statement=statement,
        actor=actor,
        actor_explicit=False,
        modality=modality,
        source_quote=quote,
        quote_start=start,
        quote_end=start + len(quote),
        references=[],
        actor_basis_uid=None,
    )


def test_metrics_and_report() -> None:
    version = _version()
    text = version.provisions[0].full_text
    gold = GoldProvision(
        regulation="ai_act",
        canonical_id="art_1.par_1",
        path="Art. 1(1)",
        requirements=[
            GoldRequirement(
                statement="The provider shall ensure data sets are relevant",
                actor="provider",
                actor_explicit=False,
                modality="shall",
                source_quote="Data sets shall be relevant",
            ),
            GoldRequirement(
                statement="The provider shall keep logs",
                actor="provider",
                actor_explicit=True,
                modality="shall",
                source_quote="Providers shall keep logs",
            ),
        ],
    )
    record = ExtractionRunRecord(
        run_id="r1",
        regulation_key="ai_act",
        celex="0X",
        provider="fake",
        model="fake-model",
        prompt_version="v",
        prompt_sha="s",
        git_rev="g",
        started_at=datetime.now(UTC),
        units=[
            UnitOutcome(
                unit_uid="0X/art_1.par_1",
                provision_uid="0X/art_1.par_1",
                path="Art. 1(1)",
                text_sha256="",
                cached=False,
                attempts=2,
                first_attempt_quotes=3,
                first_attempt_verbatim=2,
                requirements=[
                    _pred("The provider shall keep logs", "Providers shall keep logs", text),
                    _pred(
                        "The provider may delete logs",
                        "Providers may delete logs",
                        text,
                        modality="may",
                    ),
                ],
            )
        ],
    )
    result = evaluate_provision(gold, version, record, BagOfWords(), threshold=0.9)
    assert [(m.gold, m.pred) for m in result.matches] == [(1, 0)]
    (match,) = result.matches
    assert match.actor_ok and match.modality_ok and not match.actor_explicit_ok
    assert match.quote_iou == pytest.approx(1.0)
    t = totals([result])
    assert (t.precision, t.recall) == (0.5, 0.5)
    assert [(m.gold, m.pred) for m in result.quote_matches] == [(1, 0)]
    assert totals([result], "quote").recall == 0.5
    assert t.first_attempt_verbatim == pytest.approx(2 / 3)
    assert t.final_verbatim == 1.0

    calibration = Calibration(
        embedding_model="bag-of-words",
        threshold=0.9,
        f1=1.0,
        precision=1.0,
        recall=1.0,
        n_positive=1,
        n_negative=1,
        min_positive_score=0.95,
        max_negative_score=0.2,
        computed_at=datetime.now(UTC),
    )
    gold_set = GoldSet(
        version=1, status="draft", annotator="test", guidelines="x", provisions=[gold]
    )
    report = render_report([result], [record], gold_set, calibration, "abc123")
    assert "| **All** | 1 | 2 | 2 | 1 | 50.0% | 50.0% | 50.0% |" in report
    assert "missed" in report and "unmatched prediction" in report
    assert "Independence caveat" not in report
    gold_by_claude = gold_set.model_copy(update={"annotator": "Claude"})
    claude_record = record.model_copy(update={"model": "claude-opus-5-5"})
    caveat = render_report([result], [claude_record], gold_by_claude, calibration, "abc")
    assert "Independence caveat" in caveat


def test_unextracted_gold_provision_is_an_error() -> None:
    version = _version()
    record = ExtractionRunRecord(
        run_id="r",
        regulation_key="ai_act",
        celex="0X",
        provider="fake",
        model="m",
        prompt_version="v",
        prompt_sha="s",
        git_rev="g",
        started_at=datetime.now(UTC),
    )
    gold = GoldProvision(
        regulation="ai_act", canonical_id="art_1.par_1", path="Art. 1(1)", requirements=[]
    )
    with pytest.raises(ValueError, match="not extracted"):
        evaluate_provision(gold, version, record, BagOfWords(), 0.9)
