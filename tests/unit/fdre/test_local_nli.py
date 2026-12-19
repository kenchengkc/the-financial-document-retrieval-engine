import hashlib
import json
from pathlib import Path

import pytest

from fdre.evals.local_nli import (
    LABELS,
    MODEL,
    REVISION,
    DirectionPrediction,
    GrammarPrediction,
    HybridPrediction,
    OwnershipPrediction,
    PaymentPrediction,
    Prediction,
    Probabilities,
    RevisedPrediction,
    ScopedPrediction,
    ScopePrediction,
    TransactionPrediction,
    TransferPrediction,
    _event_check,
    compare,
    compare_paired,
    contrast_predictions,
    direction_controls,
    input_digest,
    payment_controls,
    summarize,
)
from fdre.evals.temporal_entailment import DATA, acquisition_trials, load_excerpts
from fdre.research.acquisition_grammar import Arc, Tree
from fdre.research.temporal_entailment import verify_acquisition

EXAMPLE = {
    "id": "summit-orbit",
    "issuer": "Summit",
    "target": "Orbit",
    "split": "evaluation",
    "text": "On August 1, 2025, we acquired Orbit.",
    "completed_on": "2025-08-01",
    "available_at": "2025-08-05T19:05:00Z",
    "accession": "0000000123-25-123456",
    "form": "10-Q",
    "url": "https://www.sec.gov/Archives/edgar/data/123/000000012325123456/example.htm",
}
PENDING = {
    "id": "summit-orbit",
    "text": "We plan to acquire Orbit.",
    "available_at": "2025-07-20T15:25:00Z",
    "accession": "0000000123-25-123450",
    "form": "10-Q",
    "url": "https://www.sec.gov/Archives/edgar/data/123/000000012325123450/before.htm",
}


def write_cases(directory: Path, *, prior: bool = False) -> None:
    (directory / "temporal_acquisitions.json").write_text(json.dumps([EXAMPLE]))
    (directory / "temporal_pending.json").write_text(json.dumps([PENDING] if prior else []))


def test_nli_only_sees_eligible_text_and_the_question(tmp_path: Path) -> None:
    write_cases(tmp_path, prior=True)
    calls = []

    def predict(premise: str, hypothesis: str) -> tuple[float, float, float]:
        calls.append((premise, hypothesis))
        return (0.1, 0.2, 0.7)

    rows = compare(tmp_path, predict)
    assert len(calls) == len(rows) == 12
    assert calls[0] == (
        "Summit: We plan to acquire Orbit.",
        "Summit had acquired Orbit by July 31, 2025.",
    )
    assert calls[2] == calls[0]
    assert calls[1][0] == "Summit: We plan to acquire Orbit. On August 1, 2025, we acquired Orbit."
    assert "expected to complete" in calls[3][0] and EXAMPLE["text"] not in calls[3][0]
    assert calls[5][0].endswith("On July 31, 2025, we acquired Orbit.")
    assert calls[7][1] == "Summit had acquired Orbit by August 1, 2025."
    assert all(row.nli == "unknown" for row in rows)
    assert rows[1].accessions == [PENDING["accession"], EXAMPLE["accession"]]
    assert all(
        row.accessions == [PENDING["accession"]] for row in rows if row.variant != "original"
    )


def test_paired_metrics_distinguish_always_yes_from_temporal_reasoning(tmp_path: Path) -> None:
    write_cases(tmp_path)
    rows = compare(tmp_path, lambda *_: (0.1, 0.8, 0.1))
    assert sum(row.probabilities is None for row in rows) == 4
    assert rows[0].nli == rows[2].nli == "unknown"
    summary = summarize(rows)
    rule, baseline, nli = summary["methods"]
    assert summary["issuers"] == 1 and summary["pairs"] == 8
    assert rule["both_dates"] == baseline["both_dates"] == 1
    assert rule["paired"] == 8 and baseline["paired"] == 6
    assert nli == {
        "name": "DeBERTa v3 small",
        "both_dates": 0,
        "at_filing": 1,
        "correct": 8,
        "paired": 3,
        "answered": 8,
        "wrong": 4,
    }
    assert summary["rule_only"] == 1 and summary["nli_only"] == 0
    assert summary["p_value"] == 1.0
    assert compare(tmp_path, lambda *_: (1.0, 0.0, 0.0))[1].nli == "no"


@pytest.mark.parametrize("bad", [(0.1, 0.4, 0.4), (-1.0, 1.0, 1.0), (float("nan"), 0.0, 1.0)])
def test_invalid_outputs_do_not_count_as_abstentions(
    tmp_path: Path, bad: tuple[float, float, float]
) -> None:
    write_cases(tmp_path)
    with pytest.raises(ValueError, match="probabilities"):
        compare(tmp_path, lambda *_: bad)


@pytest.mark.parametrize("overlap", ["issuer", "target", "cik", "accession", "split"])
def test_exclude_prior_pilot_before_inference(tmp_path: Path, overlap: str) -> None:
    write_cases(tmp_path)
    original = json.loads((DATA / "temporal_acquisitions.json").read_text())[0]
    bad = EXAMPLE.copy()
    if overlap == "cik":
        bad["url"] = bad["url"].replace("/123/", "/789019/")
    elif overlap == "accession":
        bad["accession"] = original["accession"]
        bad["url"] = bad["url"].replace(
            "000000012325123456", original["accession"].replace("-", "")
        )
    elif overlap == "split":
        bad["split"] = "calibration"
    else:
        bad[overlap] = original[overlap].upper()
        bad["text"] = bad["text"].replace("Orbit", bad["target"])
    (tmp_path / "temporal_acquisitions.json").write_text(json.dumps([bad]))
    with pytest.raises(ValueError, match=r"overlap|evaluation"):
        compare(tmp_path, lambda *_: pytest.fail("leaked into model"))


def test_incomplete_or_duplicate_trials_cannot_win_the_pair(tmp_path: Path) -> None:
    write_cases(tmp_path)
    rows = compare(tmp_path, lambda *_: (1.0, 0.0, 0.0))
    for incomplete in (rows[:6], rows[:6] * 2, rows[:-1], rows + rows, rows[:0]):
        with pytest.raises(ValueError, match="Incomplete"):
            summarize(incomplete)


def test_exact_test_counts_companies_once(tmp_path: Path) -> None:
    write_cases(tmp_path)
    rows = compare(tmp_path, lambda *_: (1.0, 0.0, 0.0))
    six = [row.model_copy(update={"deal_id": str(n)}) for n in range(6) for row in rows]
    result = summarize(six)
    assert result["rule_only"] == 6
    assert result["p_value"] == 2 / 64


def check_manifest(directory: Path) -> None:
    manifest = json.loads((directory / "manifest.json").read_text())
    assert (manifest["model"], manifest["model_revision"]) == (MODEL, REVISION)
    assert manifest["probability_order"] == list(LABELS)
    for name, digest in manifest["sha256"].items():
        assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == digest


@pytest.mark.parametrize(
    ("version", "record_type", "summary", "direct_yes", "direct_reversals"),
    [
        ("temporal-nli-v1", Prediction, "comparison.json", 32, 28),
        ("temporal-hybrid-v1", HybridPrediction, "hybrid.json", 32, 30),
        ("temporal-hybrid-v2", RevisedPrediction, "revised.json", 32, 29),
        ("temporal-hybrid-v3", ScopedPrediction, "scoped.json", 31, 25),
    ],
)
def test_frozen_run_replays_without_model_packages(
    version: str,
    record_type: type[Prediction],
    summary: str,
    direct_yes: int,
    direct_reversals: int,
) -> None:
    directory = DATA / "results" / version
    check_manifest(directory)

    saved = [
        record_type.model_validate_json(line)
        for line in (directory / "first_run.jsonl").read_text().splitlines()
    ]
    scores = {}
    for row in saved:
        if row.input_sha256 and row.probabilities:
            scores[row.input_sha256] = row.probabilities
        if isinstance(row, HybridPrediction):
            scores.update(row.event_scores)

    def replay(premise: str, hypothesis: str) -> Probabilities:
        return scores[input_digest(premise, hypothesis)]

    rows = compare(
        directory,
        replay,
        hybrid=record_type is HybridPrediction,
        revised=record_type is RevisedPrediction,
        scoped=record_type is ScopedPrediction,
    )
    assert rows == saved
    assert summarize(rows) == json.loads((Path("apps/web/app/lab") / summary).read_text())
    # A deal closed a day earlier still meets the original deadline.
    on_close = {
        (r.deal_id, r.by)
        for r in rows
        if r.variant == "original" and r.expected == "yes" and r.nli == "yes"
    }
    assert len(on_close) == direct_yes
    assert (
        sum(
            r.variant == "earlier" and (r.deal_id, r.by) in on_close and r.nli == "no" for r in rows
        )
        == direct_reversals
    )
    if issubclass(record_type, HybridPrediction):
        for row in rows:
            assert isinstance(row, HybridPrediction)
            if row.hybrid_citation:
                assert row.variant == "original" and row.hybrid_citation in row.accessions
            if row.variant == "earlier" and (row.deal_id, row.by) in on_close:
                assert row.hybrid in ("yes", "unknown")
            if row.hybrid != "unknown":
                assert row.event_date is not None
                assert (row.hybrid == "yes") == (row.event_date <= row.by)
            if isinstance(row, RevisedPrediction):
                decisions = [(row.revised, row.revised_date, row.revised_citation)]
                if isinstance(row, ScopedPrediction):
                    decisions.append((row.scoped, row.scoped_date, row.scoped_citation))
                for verdict, event_date, citation in decisions:
                    if verdict == "unknown":
                        assert event_date is None and citation is None
                    else:
                        assert verdict == row.expected and event_date is not None
                        assert (verdict == "yes") == (event_date <= row.by)
                        assert citation == (
                            row.accessions[-1] if row.variant == "original" else None
                        )


def test_previous_misses_are_supported_by_the_same_model_at_both_deadlines() -> None:
    directory = DATA / "results/temporal-hybrid-v2"
    scores = json.loads((DATA / "results/temporal-hybrid-v3/development_scores.json").read_text())
    deals, prior = load_excerpts(directory)
    previous = [
        RevisedPrediction.model_validate_json(line)
        for line in (directory / "first_run.jsonl").read_text().splitlines()
    ]
    missed = {
        r.deal_id
        for r in previous
        if r.variant == "original" and r.expected == "yes" and r.revised == "unknown"
    }
    assert len(missed) == 4

    def replay(premise: str, claim: str) -> Probabilities:
        return tuple(scores[input_digest(premise, claim)])

    for deal in deals:
        if deal.id in missed:
            confirm = _event_check(deal.issuer, deal.target, replay, {})
            for trial in acquisition_trials(deal, prior.get(deal.id)):
                if trial.variant not in {"original", "earlier"}:
                    continue
                answer = verify_acquisition(
                    deal.target,
                    trial.by,
                    trial.cutoff,
                    trial.evidence,
                    confirm_completion=confirm,
                    scoped_buyer=deal.issuer,
                )
                assert answer.verdict == trial.expected
                cited = trial.variant == "original" and trial.expected != "unknown"
                assert answer.citation == (deal.accession if cited else None)


def test_fictional_pairs_replay_separately_from_company_counts() -> None:
    directory = DATA / "results/temporal-hybrid-v3"
    saved = json.loads((directory / "pair_results.json").read_text())
    scores = {k: v for row in saved for k, v in row["event_scores"].items()}

    def replay(premise: str, claim: str) -> Probabilities:
        return tuple(scores[input_digest(premise, claim)])

    rows = contrast_predictions(directory / "pairs.json", replay)
    assert json.loads(json.dumps(rows)) == saved
    for reader, passed in (("revised", 2), ("scoped", 4)):
        assert len(rows) == 24
        assert all(row[reader] == "unknown" for row in rows if row["side"] == "negative")
        assert sum(row[reader] == "yes" for row in rows if row["side"] == "positive") == passed


def test_hybrid_uses_one_undated_event_judgment_for_both_dates_and_edits(tmp_path: Path) -> None:
    write_cases(tmp_path, prior=True)
    event_calls = []

    def predict(premise: str, hypothesis: str) -> Probabilities:
        if " by " in hypothesis:
            return (0.8, 0.1, 0.1)
        event_calls.append((premise, hypothesis))
        if "partnership" in premise:
            return (0.02, 0.05, 0.93)
        return (0.05, 0.93, 0.02)

    rows = compare(tmp_path, predict, hybrid=True)
    assert event_calls == [
        ("Summit: On that date, we acquired Orbit.", "Summit completed the acquisition of Orbit."),
        (
            "Summit: The acquisition of Orbit by Summit closed on that date.",
            "Summit completed the acquisition of Orbit.",
        ),
        (
            "Summit: On that date, Summit and Orbit expanded their distribution partnership.",
            "Summit completed the acquisition of Orbit.",
        ),
    ]
    stats = summarize(rows)
    assert stats["methods"][-1] == {
        "name": "Hybrid",
        "at_filing": 2,
        "both_dates": 1,
        "paired": 10,
        "earlier": 1,
        "partnership": 2,
        "wrong": 0,
        "answered": 6,
        "correct": 14,
    }
    assert stats["guards_only"]["partnership"] == 0
    assert stats["methods"][2]["earlier"] == 0
    assert stats["hybrid_only"] == 1 and stats["nli_only"] == 0
    assert rows[1].model_dump()["hybrid_citation"] == EXAMPLE["accession"]
    for row in rows:
        if row.variant != "original" or row.expected == "unknown":
            assert row.model_dump()["hybrid_citation"] is None


@pytest.mark.parametrize("scores", [(0.1, 0.2, 0.7), (0.0, 0.5, 0.5), (0.8, 0.1, 0.1)])
def test_semantic_rejection_costs_coverage_even_if_the_date_is_valid(
    tmp_path: Path, scores: Probabilities
) -> None:
    write_cases(tmp_path)
    rows = compare(tmp_path, lambda *_: scores, hybrid=True)
    stats = summarize(rows)
    assert stats["methods"][-1]["both_dates"] == 0
    assert stats["methods"][-1]["answered"] == 0
    assert stats["guards_only"]["both_dates"] == 1
    assert stats["guards_only"]["correct"] == 12


def test_hybrid_excludes_previous_nli_buyers_before_any_scoring(tmp_path: Path) -> None:
    write_cases(tmp_path)
    nli_file = DATA / "results/temporal-nli-v1/temporal_acquisitions.json"
    (tmp_path / "temporal_acquisitions.json").write_text(nli_file.read_text())
    with pytest.raises(ValueError, match="overlap"):
        compare(tmp_path, lambda *_: pytest.fail("read a previously seen buyer"), hybrid=True)


def test_revised_reader_retains_both_parties_and_masks_dates(tmp_path: Path) -> None:
    write_cases(tmp_path)
    reviews = []

    def predict(premise: str, hypothesis: str) -> Probabilities:
        if hypothesis == "The acquisition of Orbit by Summit was completed.":
            reviews.append(premise)
            return (0.1, 0.8, 0.1)
        return (0.1, 0.2, 0.7)

    rows = compare(tmp_path, predict, revised=True)
    assert reviews == [
        "Summit: On that date, we acquired Orbit.",
        "Summit: The acquisition of Orbit by Summit closed on that date.",
    ]
    summary = summarize(rows)
    assert summary["revised_only"] == 1 and summary["hybrid_only"] == 0
    assert summary["methods"][-1]["correct"] == 14
    assert summary["methods"][-1]["reversals"] == 0
    assert rows[1].model_dump()["revised_citation"] == EXAMPLE["accession"]
    assert rows[5].model_dump()["revised_citation"] is None


def test_revised_reader_does_not_retry_a_contradiction_without_the_buyer(tmp_path: Path) -> None:
    write_cases(tmp_path)
    case = {**EXAMPLE, "text": "On August 1, 2025, Apex acquired Orbit."}
    (tmp_path / "temporal_acquisitions.json").write_text(json.dumps([case]))

    def predict(premise: str, hypothesis: str) -> Probabilities:
        assert "Summit" in hypothesis and "Orbit" in hypothesis
        return (0.9, 0.05, 0.05)

    rows = compare(tmp_path, predict, revised=True)
    assert rows[1].model_dump()["revised"] == "unknown"
    assert rows[1].model_dump()["revised_citation"] is None


def test_revised_reader_rejects_all_published_hybrid_cases(tmp_path: Path) -> None:
    write_cases(tmp_path)
    data = DATA / "results/temporal-hybrid-v1/temporal_acquisitions.json"
    (tmp_path / "temporal_acquisitions.json").write_text(data.read_text())
    with pytest.raises(ValueError, match="overlap"):
        compare(tmp_path, lambda *_: pytest.fail("published case leaked"), revised=True)


def test_scope_changes_admission_only_and_reuses_event_scores(tmp_path: Path) -> None:
    write_cases(tmp_path, prior=True)
    case = {**EXAMPLE, "text": "Orbit, which we acquired on August 1, 2025, makes tools."}
    (tmp_path / "temporal_acquisitions.json").write_text(json.dumps([case]))
    calls = []

    def predict(premise: str, claim: str) -> Probabilities:
        calls.append((premise, claim))
        return (0.01, 0.98, 0.01)

    rows = compare(tmp_path, predict, scoped=True)
    question = "The acquisition of Orbit by Summit was completed."
    events = [pair for pair in calls if pair[1] == question]
    assert events == [
        ("Summit: Orbit, which we acquired on that date, makes tools.", question),
        ("Summit: The acquisition of Orbit by Summit closed on that date.", question),
    ]
    for row in rows:
        assert isinstance(row, ScopedPrediction)
        assert row.scoped == row.expected
        if row.variant == "original" and row.expected != "unknown":
            assert row.revised == "unknown"
            assert row.scoped_citation == EXAMPLE["accession"]
            assert str(row.scoped_date) == EXAMPLE["completed_on"]
        else:
            assert row.scoped_citation is None
    summary = summarize(rows)
    assert summary["scoped_only"] == 1 and summary["revised_only"] == 0
    assert summary["methods"][-1]["reversals"] == 0
    assert summary["methods"][-1]["early_answers"] == 0


def test_scope_excludes_last_study_before_inference(tmp_path: Path) -> None:
    write_cases(tmp_path)
    data = DATA / "results/temporal-hybrid-v2/temporal_acquisitions.json"
    (tmp_path / "temporal_acquisitions.json").write_text(data.read_text())
    with pytest.raises(ValueError, match="overlap"):
        compare(tmp_path, lambda *_: pytest.fail("previous cohort scored"), scoped=True)


def test_grammar_study_excludes_all_previous_buyers_before_parsing(tmp_path: Path) -> None:
    write_cases(tmp_path)
    previous = DATA / "results/temporal-hybrid-v3/temporal_acquisitions.json"
    (tmp_path / previous.name).write_bytes(previous.read_bytes())
    with pytest.raises(ValueError, match="overlap"):
        compare_paired(
            tmp_path,
            lambda *_: pytest.fail("scored an earlier buyer"),
            lambda _: pytest.fail("parsed an earlier buyer"),
        )


def test_grammar_benchmark_shares_masked_inputs_and_scores_between_readers(tmp_path: Path) -> None:
    write_cases(tmp_path)
    case = {**EXAMPLE, "text": "On August 1, 2025 Summit purchased Orbit."}
    (tmp_path / "temporal_acquisitions.json").write_text(json.dumps([case]))
    parses = []
    calls = []

    def parse(text: str) -> Tree:
        parses.append(text)
        if text == "On that date BuyerCo purchased TargetCo.":
            return (
                Arc("On", "prep", 4),
                Arc("that", "det", 2),
                Arc("date", "pobj", 0),
                Arc("BuyerCo", "nsubj", 4),
                Arc("purchased", "ROOT", 4),
                Arc("TargetCo", "dobj", 4),
                Arc(".", "punct", 4),
            )
        return (Arc(text, "ROOT", 0),)

    def predict(premise: str, hypothesis: str) -> Probabilities:
        assert hypothesis == "The acquisition of Orbit by Summit was completed."
        calls.append(premise)
        return (0.05, 0.9, 0.05)

    rows = compare_paired(tmp_path, predict, parse)
    assert len(parses) == 4  # Original, plan, paraphrase and partnership.
    assert calls == [
        "Summit: On that date Summit purchased Orbit.",
        "Summit: The acquisition of Orbit by Summit closed on that date.",
    ]
    assert isinstance(rows[0], GrammarPrediction)
    assert isinstance(rows[1], GrammarPrediction)
    assert isinstance(rows[5], GrammarPrediction)
    assert not rows[0].trees and not rows[0].event_scores
    assert rows[1].trees == rows[5].trees
    assert rows[1].scoped == "unknown" and rows[1].grammar == "no"
    assert rows[1].cue == "purchase" and rows[1].grammar_citation == EXAMPLE["accession"]
    result = summarize(rows)
    assert (result["grammar_only"], result["scoped_only"]) == (1, 0)
    assert result["methods"][1]["correct"] == 14


def test_frozen_grammar_comparison_replays_without_model_or_parser_packages() -> None:
    directory = DATA / "results/temporal-hybrid-v4"
    check_manifest(directory)

    saved = [
        GrammarPrediction.model_validate_json(line)
        for line in (directory / "first_run.jsonl").read_text().splitlines()
    ]
    scores = {k: v for row in saved for k, v in row.event_scores.items()}
    trees = {k: v for row in saved for k, v in row.trees.items()}

    def replay(premise: str, claim: str) -> Probabilities:
        return scores[input_digest(premise, claim)]

    rows = compare_paired(directory, replay, trees.__getitem__)
    assert rows == saved
    assert summarize(rows) == json.loads(Path("apps/web/app/lab/grammar.json").read_text())
    for row in rows:
        assert isinstance(row, GrammarPrediction)
        for verdict, event_date, citation in [
            (row.scoped, row.scoped_date, row.scoped_citation),
            (row.grammar, row.grammar_date, row.grammar_citation),
        ]:
            if verdict == "unknown":
                assert event_date is None and citation is None
            else:
                assert verdict == row.expected and event_date is not None
                assert (verdict == "yes") == (event_date <= row.by)
                assert citation == (row.accessions[-1] if row.variant == "original" else None)

    pairs = json.loads((directory / "pair_results.json").read_text())
    scores = {k: tuple(v) for r in pairs for k, v in r["event_scores"].items()}
    trees = {k: tuple(Arc(*arc) for arc in v) for r in pairs for k, v in r["trees"].items()}
    results = contrast_predictions(directory / "pairs.json", replay, parse=trees.__getitem__)
    assert json.loads(json.dumps(results)) == pairs
    assert len(results) == 24
    for method in ("scoped", "grammar"):
        assert sum(row[method] == "yes" for row in results if row["side"] == "negative") == 1
        assert (
            sum(
                positive[method] == "yes" and negative[method] == "unknown"
                for positive, negative in zip(results[::2], results[1::2], strict=True)
            )
            == 4
        )


def test_direction_study_rejects_previous_grammar_buyers(tmp_path: Path) -> None:
    write_cases(tmp_path)
    previous = DATA / "results/temporal-hybrid-v4/temporal_acquisitions.json"
    (tmp_path / previous.name).write_bytes(previous.read_bytes())
    with pytest.raises(ValueError, match="overlap"):
        compare_paired(tmp_path, lambda *_: pytest.fail("scored an earlier buyer"))


def test_seller_check_shares_the_positive_model_score_and_preserves_the_baseline(
    tmp_path: Path,
) -> None:
    write_cases(tmp_path)
    inputs = []

    def predict(premise: str, claim: str) -> Probabilities:
        inputs.append(premise)
        return (0.01, 0.98, 0.01)

    rows = compare_paired(tmp_path, predict)
    for row in rows:
        assert isinstance(row, DirectionPrediction)
        assert row.direction == row.scoped == row.expected
    assert len(inputs) == 2
    assert summarize(rows)["direction_only"] == 0
    inputs.clear()
    pairs = direction_controls(tmp_path, predict)
    assert [(r["scoped"], r["direction"]) for r in pairs] == [("yes", "yes"), ("yes", "unknown")]
    assert inputs == [
        "Summit: Effective that date, Orbit was acquired by Summit.",
        "Summit: Effective that date, Orbit was acquired from Summit.",
    ]


@pytest.mark.parametrize(
    ("version", "record_type", "expected_pairs"),
    [
        (
            "v5",
            DirectionPrediction,
            [
                ("control_results.json", 32, 32, (32, 0), (0, 32)),
                ("pair_results.json", 24, 8, (6, 1), (2, 7)),
            ],
        ),
        (
            "v6",
            PaymentPrediction,
            [
                ("control_results.json", 32, 31, (27, 0), (4, 31)),
                ("pair_results.json", 24, 3, (1, 0), (2, 3)),
            ],
        ),
    ],
)
def test_frozen_role_checks_preserve_filing_answers_and_correct_role_errors(
    version: str,
    record_type: type[DirectionPrediction | PaymentPrediction],
    expected_pairs: list[tuple[str, int, int, tuple[int, int], tuple[int, int]]],
) -> None:
    payment = record_type is PaymentPrediction
    baseline, candidate = record_type.readers
    directory = DATA / f"results/temporal-hybrid-{version}"
    check_manifest(directory)

    saved = [
        record_type.model_validate_json(line)
        for line in (directory / "first_run.jsonl").read_text().splitlines()
    ]
    scores = {k: v for row in saved for k, v in row.event_scores.items()}

    def replay(premise: str, claim: str) -> Probabilities:
        return scores[input_digest(premise, claim)]

    rows = compare_paired(directory, replay, payment=payment)
    assert rows == saved
    assert summarize(rows) == json.loads(Path(f"apps/web/app/lab/{candidate}.json").read_text())
    assert len(rows) == 448
    for row in saved:
        for suffix in ("", "_date", "_citation"):
            assert getattr(row, baseline + suffix) == getattr(row, candidate + suffix)
        if row.direction == "unknown":
            assert row.direction_date is None and row.direction_citation is None
        else:
            assert row.direction == row.expected and row.direction_date is not None
            assert (row.direction == "yes") == (row.direction_date <= row.by)
            assert row.direction_citation == (
                row.accessions[-1] if row.variant == "original" else None
            )

    controls = payment_controls if payment else direction_controls
    for filename, count, positives, errors, passed in expected_pairs:
        frozen = json.loads((directory / filename).read_text())
        scores = {k: tuple(v) for r in frozen for k, v in r["event_scores"].items()}
        results = (
            controls(directory, replay)
            if filename == "control_results.json"
            else contrast_predictions(
                directory / "pairs.json", replay, direction=not payment, payment=payment
            )
        )
        assert json.loads(json.dumps(results)) == frozen
        good, bad = results[::2], results[1::2]
        assert len(good) == len(bad) == count
        assert all(r[candidate] == r[baseline] for r in good)
        assert sum(r[candidate] == "yes" for r in good) == positives
        assert all(r[candidate] == "unknown" or r[candidate] == r[baseline] for r in bad)
        for method, wrong, correct in zip(record_type.readers, errors, passed, strict=True):
            assert sum(r[method] == "yes" for r in bad) == wrong
            assert (
                sum(
                    a[method] == "yes" and b[method] == "unknown"
                    for a, b in zip(good, bad, strict=True)
                )
                == correct
            )


def test_payment_check_corrects_the_previous_recipient_error_with_recorded_scores() -> None:
    directory = DATA / "results/temporal-hybrid-v5"
    frozen = json.loads((directory / "pair_results.json").read_text())
    scores = {k: tuple(v) for row in frozen for k, v in row["event_scores"].items()}

    def replay(premise: str, claim: str) -> Probabilities:
        return scores[input_digest(premise, claim)]

    results = contrast_predictions(directory / "pairs.json", replay, payment=True)
    assert [r["direction"] for r in results] == [r["direction"] for r in frozen]
    assert all(r["payment"] == r["direction"] for r in results[::2])
    assert all(r["payment"] == "unknown" for r in results[1::2])
    assert [r["buyer"] for r in results if r["payment"] != r["direction"]] == ["Belmorren Rail"]


def test_payment_study_rejects_previous_seller_buyers_before_scoring(tmp_path: Path) -> None:
    write_cases(tmp_path)
    previous = DATA / "results/temporal-hybrid-v5/temporal_acquisitions.json"
    (tmp_path / previous.name).write_bytes(previous.read_bytes())
    with pytest.raises(ValueError, match="overlap"):
        compare_paired(tmp_path, lambda *_: pytest.fail("scored an earlier buyer"), payment=True)


def test_payment_baseline_includes_seller_check_and_shares_model_scores(tmp_path: Path) -> None:
    write_cases(tmp_path)
    inputs = []

    def predict(premise: str, claim: str) -> Probabilities:
        inputs.append(premise)
        return (0.01, 0.98, 0.01)

    rows = compare_paired(tmp_path, predict, payment=True)
    for row in rows:
        assert isinstance(row, PaymentPrediction)
        assert row.payment == row.direction == row.expected
    assert len(inputs) == 2
    assert summarize(rows)["payment_only"] == 0
    pairs = [
        {
            "buyer": "Summit",
            "target": "Orbit",
            "positive": "On October 13, 2023, Delta received cash when Summit bought Orbit.",
            "negative": "On October 13, 2023, Summit received cash when Delta bought Orbit.",
        },
        {
            "buyer": "Summit",
            "target": "Orbit",
            "positive": "On October 13, 2023, Orbit was acquired by Summit.",
            "negative": "On October 13, 2023, Orbit was acquired from Summit.",
        },
    ]
    (tmp_path / "pairs.json").write_text(json.dumps(pairs))
    results = contrast_predictions(tmp_path / "pairs.json", predict, payment=True)
    assert [(r["direction"], r["payment"]) for r in results] == [
        ("yes", "yes"),
        ("yes", "unknown"),
        ("yes", "yes"),
        ("unknown", "unknown"),
    ]
    assert len(inputs) == 5


def test_payment_controls_rotate_the_other_party_without_changing_the_target(
    tmp_path: Path,
) -> None:
    write_cases(tmp_path)
    calls = []

    def predict(premise: str, claim: str) -> Probabilities:
        calls.append((premise, claim))
        return (0.01, 0.98, 0.01)

    with pytest.raises(ValueError, match="two distinct buyers"):
        payment_controls(tmp_path, predict)
    other = {
        **EXAMPLE,
        "id": "delta-nova",
        "issuer": "Delta",
        "target": "Nova",
        "text": "On August 1, 2025, Delta acquired Nova.",
        "accession": "0000000456-25-123456",
        "url": EXAMPLE["url"].replace("123/", "456/").replace("012325", "045625"),
    }
    (tmp_path / "temporal_acquisitions.json").write_text(json.dumps([EXAMPLE, other]))
    rows = payment_controls(tmp_path, predict)
    assert len(calls) == 4
    assert [r["payment"] for r in rows] == ["yes", "unknown", "yes", "unknown"]
    for i, (buyer, recipient, target) in enumerate(
        [("Summit", "Delta", "Orbit"), ("Delta", "Summit", "Nova")]
    ):
        claim = f"The acquisition of {target} by {buyer} was completed."
        for offset, (a, b) in enumerate([(recipient, buyer), (buyer, recipient)]):
            premise = (
                f"{buyer}: {a} received payment in full when {b} bought {target} on that date."
            )
            assert calls[2 * i + offset] == (premise, claim)


def test_transfer_study_excludes_all_previous_payment_buyers() -> None:
    previous = DATA / "results/temporal-hybrid-v6"
    with pytest.raises(ValueError, match="overlap"):
        compare_paired(previous, lambda *_: pytest.fail("scored an earlier buyer"), transfer=True)


def test_transfer_study_compares_the_payment_reader_and_checks_dates(tmp_path: Path) -> None:
    write_cases(tmp_path)
    case = {**EXAMPLE, "text": "On August 1, 2025, Summit purchased Orbit."}
    (tmp_path / "temporal_acquisitions.json").write_text(json.dumps([case]))
    inputs = []

    def predict(premise: str, claim: str) -> Probabilities:
        inputs.append(premise)
        return (0.01, 0.98, 0.01)

    rows = compare_paired(tmp_path, predict, transfer=True)
    assert len(inputs) == 2
    assert summarize(rows)["transfer_only"] == 1
    for row in rows:
        assert isinstance(row, TransferPrediction)
        assert row.transfer == row.expected
        if row.variant == "original" and row.expected != "unknown":
            assert row.payment == "unknown"
            assert row.transfer_citation == EXAMPLE["accession"]
            assert str(row.transfer_date) == EXAMPLE["completed_on"]

    pair = {
        "buyer": "Summit",
        "target": "Orbit",
        "positive": "Delta sold Orbit to Summit on October 13, 2023.",
        "negative": "Summit received cash when Delta bought Orbit on October 13, 2023.",
    }
    path = tmp_path / "pairs.json"
    path.write_text(json.dumps([pair]))
    positive, negative = contrast_predictions(path, predict, transfer=True)
    assert inputs[2:] == ["Summit: Delta sold Orbit to Summit on that date."]
    assert positive["payment"] == negative["payment"] == negative["transfer"] == "unknown"
    assert positive["transfer"] == positive["transfer_earlier"] == "yes"
    assert positive["transfer_before"] == "no"
    assert positive["transfer_unavailable"] == "unknown"
    assert negative["transfer_before"] == negative["transfer_earlier"] == "unknown"


def test_ownership_study_rejects_the_first_transfer_sample_and_keeps_its_baseline(
    tmp_path: Path,
) -> None:
    def predict(_: str, __: str) -> Probabilities:
        return (0.01, 0.98, 0.01)

    with pytest.raises(ValueError, match="overlap"):
        compare_paired(DATA / "results/temporal-hybrid-v7", predict, ownership=True)
    with pytest.raises(ValueError, match="Select one"):
        compare_paired(tmp_path, predict, ownership=True, transfer=True)
    write_cases(tmp_path)
    case = {**EXAMPLE, "text": "On August 1, 2025, Summit purchased all equity interests in Orbit."}
    (tmp_path / "temporal_acquisitions.json").write_text(json.dumps([case]))
    rows = compare_paired(tmp_path, predict, ownership=True)
    summary = summarize(rows)
    assert (summary["ownership_only"], summary["payment_only"]) == (1, 0)
    assert summary["methods"][1]["correct"] == 14


EventStudy = TransferPrediction | OwnershipPrediction | ScopePrediction | TransactionPrediction
EVENT_STUDIES: dict[str, type[EventStudy]] = {
    "v7": TransferPrediction,
    "v8": OwnershipPrediction,
    "v9": ScopePrediction,
    "v10": TransactionPrediction,
}


@pytest.mark.parametrize(
    ("version", "gained", "lost"), [("v7", 0, 0), ("v8", 1, 1), ("v9", 0, 0), ("v10", 0, 0)]
)
def test_frozen_event_studies_replay_on_the_same_filing_evidence(
    version: str, gained: int, lost: int
) -> None:
    record = EVENT_STUDIES[version]
    directory = DATA / f"results/temporal-hybrid-{version}"
    check_manifest(directory)
    saved = [
        record.model_validate_json(line)
        for line in (directory / "first_run.jsonl").read_text().splitlines()
    ]
    scores = {key: value for row in saved for key, value in row.event_scores.items()}

    def replay(premise: str, claim: str) -> Probabilities:
        return scores[input_digest(premise, claim)]

    rows = compare_paired(
        directory,
        replay,
        transfer=version == "v7",
        ownership=version == "v8",
        scope=version == "v9",
        transaction=version == "v10",
    )
    assert rows == saved and len(rows) == 448
    baseline, candidate = record.readers
    summary = summarize(rows)
    assert summary == json.loads(Path(f"apps/web/app/lab/{candidate}.json").read_text())
    assert (summary[f"{candidate}_only"], summary[f"{baseline}_only"]) == (gained, lost)
    for row in saved:
        if version in {"v7", "v9", "v10"}:
            for suffix in ("", "_date", "_citation"):
                assert getattr(row, baseline + suffix) == getattr(row, candidate + suffix)
        for method in record.readers:
            verdict = getattr(row, method)
            event = getattr(row, method + "_date")
            citation = getattr(row, method + "_citation")
            if verdict == "unknown":
                assert event is None and citation is None
            else:
                assert verdict == row.expected
                assert (verdict == "yes") == (event <= row.by)
                assert citation == (row.accessions[-1] if row.variant == "original" else None)

    if version == "v8":
        # Post-hoc replay of the retained first reader on the second sample.
        retained = compare_paired(directory, replay, transfer=True)
        result = summarize(retained)
        assert (result["transfer_only"], result["payment_only"]) == (1, 0)
        assert result["methods"][1]["wrong"] == result["methods"][1]["reversals"] == 0
        for trial in retained:
            assert isinstance(trial, TransferPrediction)
            if trial.payment != "unknown":
                assert trial.transfer == trial.payment


@pytest.mark.parametrize(
    ("version", "pairs_version", "filename", "total", "passed", "errors", "recognized"),
    [
        ("v7", "v6", "development_results.json", 24, (3, 17), (0, 0), (3, 17)),
        ("v7", "v7", "pair_results.json", 32, (4, 5), (6, 6), (9, 10)),
        ("v8", "v6", "development_results.json", 24, (3, 17), (0, 0), (3, 17)),
        ("v8", "v7", "previous_pairs.json", 32, (4, 11), (6, 0), (9, 11)),
        ("v8", "v8", "pair_results.json", 32, (4, 4), (0, 0), (4, 4)),
        ("v9", "v7", "development_results.json", 32, (5, 10), (6, 0), (10, 10)),
        ("v9", "v9", "pair_results.json", 32, (17, 22), (8, 3), (25, 25)),
        ("v10", "v9", "development_results.json", 32, (22, 25), (3, 0), (25, 25)),
        ("v10", "v10", "pair_results.json", 48, (30, 34), (6, 2), (35, 35)),
    ],
)
def test_event_pairs_replay_role_and_date_edits(
    version: str,
    pairs_version: str,
    filename: str,
    total: int,
    passed: tuple[int, int],
    errors: tuple[int, int],
    recognized: tuple[int, int],
) -> None:
    directory = DATA / f"results/temporal-hybrid-{version}"
    path = DATA / f"results/temporal-hybrid-{pairs_version}/pairs.json"
    frozen = json.loads((directory / filename).read_text())
    scores = {k: tuple(v) for row in frozen for k, v in row["event_scores"].items()}

    def replay(premise: str, claim: str) -> Probabilities:
        return scores[input_digest(premise, claim)]

    rows = contrast_predictions(
        path,
        replay,
        transfer=version == "v7",
        ownership=version == "v8",
        scope=version == "v9",
        transaction=version == "v10",
    )
    assert json.loads(json.dumps(rows)) == frozen
    baseline, candidate = EVENT_STUDIES[version].readers
    positives, negatives = rows[::2], rows[1::2]
    assert len(positives) == len(negatives) == total
    assert all(r[candidate] == "yes" for r in positives if r[baseline] == "yes")
    assert all(r[candidate] == "unknown" for r in negatives if r[baseline] == "unknown")
    for method, correct, wrong, supported in zip(
        (baseline, candidate), passed, errors, recognized, strict=True
    ):
        assert sum(r[method] == "yes" for r in positives) == supported
        assert (
            sum(
                a[method] == "yes" and b[method] == "unknown"
                for a, b in zip(positives, negatives, strict=True)
            )
            == correct
        )
        assert sum(b[method] == "yes" for b in negatives) == wrong
        for row in rows:
            assert row[method + "_unavailable"] == "unknown"
            assert row[method + "_earlier"] == row[method]
            assert row[method + "_before"] == ("no" if row[method] == "yes" else "unknown")


def test_scope_study_compares_the_retained_transfer_reader(tmp_path: Path) -> None:
    def predict(_: str, __: str) -> Probabilities:
        return (0.01, 0.98, 0.01)

    with pytest.raises(ValueError, match="overlap"):
        compare_paired(DATA / "results/temporal-hybrid-v8", predict, scope=True)
    with pytest.raises(ValueError, match="Select one"):
        compare_paired(tmp_path, predict, scope=True, transfer=True)
    write_cases(tmp_path)
    case = {**EXAMPLE, "text": "On August 1, 2025, Summit purchased Orbit."}
    (tmp_path / "temporal_acquisitions.json").write_text(json.dumps([case]))
    rows = compare_paired(tmp_path, predict, scope=True)
    assert summarize(rows)["methods"][0]["correct"] == 14
    pair = {
        "buyer": "Summit",
        "target": "Orbit",
        "positive": "On October 13, 2023, Summit bought Orbit.",
        "negative": "On October 13, 2023, Summit bought the machinery of Orbit.",
    }
    path = tmp_path / "pairs.json"
    path.write_text(json.dumps([pair]))
    positive, negative = contrast_predictions(path, predict, scope=True)
    assert positive["transfer"] == positive["scope"] == positive["scope_earlier"] == "yes"
    assert positive["scope_before"] == "no" and positive["scope_unavailable"] == "unknown"
    assert negative["transfer"] == "yes" and negative["scope"] == "unknown"


def test_transaction_comparison_uses_purchase_scope_and_rejects_old_buyers(tmp_path: Path) -> None:
    def predict(_: str, __: str) -> Probabilities:
        return (0.01, 0.98, 0.01)

    with pytest.raises(ValueError, match="overlap"):
        compare_paired(DATA / "results/temporal-hybrid-v9", predict, transaction=True)
    with pytest.raises(ValueError, match="Select one"):
        compare_paired(tmp_path, predict, scope=True, transaction=True)
    write_cases(tmp_path)
    rows = compare_paired(tmp_path, predict, transaction=True)
    assert summarize(rows)["transaction_only"] == 0
    assert summarize(rows)["scope_only"] == 0

    path = tmp_path / "pairs.json"
    pair = {
        "buyer": "Summit",
        "target": "Orbit",
        "positive": "On October 13, 2023, Summit bought Orbit.",
        "negative": "On October 13, 2023, Summit bought the notes of Orbit.",
    }
    property_sale = "On October 13, 2023, Summit bought a building owned by Orbit."
    path.write_text(json.dumps([pair, {**pair, "negative": property_sale}]))
    positive, notes, _, building = contrast_predictions(path, predict, transaction=True)
    assert notes["scope"] == notes["transaction"] == "unknown"
    assert building["scope"] == "yes" and building["transaction"] == "unknown"
    assert positive["transaction"] == positive["transaction_earlier"] == "yes"
    assert positive["transaction_before"] == "no"
    assert positive["transaction_unavailable"] == "unknown"
