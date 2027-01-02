"""Recompute the published filing results without private traces or model weights."""

import csv
import json
from collections import Counter
from pathlib import Path

import pytest

from fdre.evals.datasets import compute_dataset_sha256, load_jsonl_dataset

DATA = Path(__file__).resolve().parents[3] / "data/evals/claim_support"


@pytest.mark.parametrize(
    ("prefix", "dataset", "expected"),
    [
        (
            "",
            "holdout",
            {"extract": 33, "small": 8, "checked-small": 6, "large": 28, "checked-large": 29},
        ),
        ("period-", "period-challenge", {"before": 2, "final": 8}),
    ],
)
def test_frozen_claim_outcomes(prefix: str, dataset: str, expected: dict[str, int]) -> None:
    questions = load_jsonl_dataset(DATA / f"{dataset}.jsonl")
    report = json.loads((DATA / f"{prefix}results.json").read_text(encoding="utf-8"))
    assert compute_dataset_sha256(questions) == report["evaluation"]
    with (DATA / f"{prefix}outcomes.csv").open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert set(report["profiles"]) == set(expected) == {r["reader"] for r in rows}
    for reader, count in expected.items():
        metrics = report["profiles"][reader]
        group = [r for r in rows if r["reader"] == reader]
        for question, row in zip(questions, group, strict=True):
            assert question.question_id == row["question_id"]
            assert bool(row["claim_sha256"]) == bool(row["review_id"]) == (not row["abstention"])
            assert (row["scope"] == "hit") == bool(row["search_rank"])
            if prefix and question.should_abstain:
                assert row["candidates"] == "0" and row["abstention"]
            for task in ("support", "accuracy"):
                first, second = row[task + "_1"], row[task + "_2"]
                assert row[task] == (first if first == second else "unclear")
            passed = (
                not question.should_abstain
                and row["support"] == "supported"
                and row["accuracy"] == "correct"
            )
            assert int(row["supported_correct"]) == int(passed)
        assert sum(int(r["supported_correct"]) for r in group) == count
        assert metrics["by_category"]["all"]["supported_correct"] == count
        support = Counter(r["support"] or "abstained" for r in group)
        assert support == Counter(metrics["support"]["answers"])
        for stage, hits in metrics["stage_hits"].items():
            assert sum(bool(r[stage + "_rank"]) for r in group) == hits


def test_cutoff_pairs_are_frozen_and_use_other_issuers() -> None:
    pairs = load_jsonl_dataset(DATA / "period-challenge.jsonl")
    assert compute_dataset_sha256(pairs) == (
        "fe975660812b2ea4ddfe34f13ac1e94e6e0554c7558e8572879d107137b8f8c9"
    )
    prior = {t for q in load_jsonl_dataset(DATA / "holdout.jsonl") for t in q.expected_tickers}
    assert len(pairs) == 32
    for fact, control in zip(pairs[::2], pairs[1::2], strict=True):
        assert fact.expected_tickers == control.expected_tickers
        assert not prior.intersection(fact.expected_tickers)
        assert not fact.should_abstain and fact.relevant_evidence
        assert control.should_abstain and not control.relevant_evidence
