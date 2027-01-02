"""A faithful quote may still leave the question unanswered."""

from pathlib import Path
from typing import Any

import pytest


@pytest.mark.parametrize(
    ("question", "answer", "margin", "expected"),
    [
        (
            "How many supermarkets had both a pharmacy and a fuel center?",
            "Of 2,697 supermarkets, 2,250 had pharmacies and 1,731 had fuel centers.",
            11.0,
            "separate_counts",
        ),
        (
            "What were R&D expenses for fiscal 2025?",
            "2025 R&D expenses decreased by $2.8 billion, or 17%, from 2024.",
            0.5,
            "change_only",
        ),
        (
            "How much share repurchase authorization remained?",
            "As of 30 September 2025, $485.3 in share repurchase authorization remained.",
            -0.4,
            "ambiguous_scale",
        ),
        (
            "What dollar value did the firm exclude from its remaining performance obligations?",
            "The transaction price allocated to remaining obligations was $2,135.6 million.",
            -5.26,
            "unlikely_answer",
        ),
        (
            "What were the reserves at the Tanami mine?",
            "Across all sites, gold reserves were 118.2 million ounces.",
            3.3,
            "missing_site",
        ),
        ("How many outlets had both services?", "Of 200 stores, 50 had both.", 3, "pass"),
        ("What were sales?", "Sales rose by $2 million to $99 million.", 2, "pass"),
        ("What were sales?", "Sales rose by $2 million to a record $99 million.", 2, "pass"),
        ("What were sales?", "Sales rose by $2 million compared to 2024.", 2, "change_only"),
        ("Which mine produced the most gold?", "The Ridge mine produced the most.", 4, "pass"),
        ("What did the Red mine produce?", "The Redwood mine produced gold.", 4, "missing_site"),
        ("How many jobs did it add?", "Jobs increased by 100.", 4, "pass"),
        ("What was revenue?", "Revenue was $14.8B.", 3, "pass"),
        ("What were sales?", "Sales were US$2.3bn.", 5, "pass"),
        ("How much did costs fall?", "Costs decreased by $2 million.", 2, "pass"),
        ("What was the share price?", "The price was $12.5 per share.", 1, "pass"),
        ("What was the debt?", "Debt totaled $485.3 million.", 1, "pass"),
        ("Which firm bought it?", "The buyer was Example Inc.", 5.8, "pass"),
        ("How many sites?", "We manage five plants.", None, "too_long"),
        ("Who bought it?", "The buyer was Example.", -4, "pass"),
        ("Who bought it?", "The value was $56 million.", -4.1, "unlikely_answer"),
    ],
)
def test_relevance_checks_the_requested_fact(
    question: str, answer: str, margin: float | None, expected: str
) -> None:
    from fdre.answering.relevance import assess

    assert assess(question, answer, margin) == expected


def test_invalid_model_score_cannot_pass() -> None:
    from fdre.answering.relevance import assess

    with pytest.raises(ValueError, match="finite"):
        assess("What does it produce?", "Toys.", float("nan"))


@pytest.mark.parametrize(
    ("original", "rewritten"),
    [
        ("a 50-basis-point rise", "a 0.5-percentage-point rise"),
        ("-25 basis points", "-0.25 percentage points"),
        ("+50 basis points", "+0.5 percentage points"),
        ("25\u201350 basis points", "25\u201350 basis points"),
        ("1\u202f000 basis points", "1\u202f000 basis points"),
        ("between 25 and 50 basis points", "between 25 and 50 basis points"),
        ("25 ± 10 basis points", "25 ± 10 basis points"),
        ("25 to 50 basis points", "25 to 50 basis points"),
        ("12.5 basis points", "0.125 percentage points"),
        ("1,000 basis points", "10 percentage points"),
        ("100 basis points", "1 percentage point"),
        ("50 bps or 0.5%", "50 bps or 0.5%"),
        ("1/2 basis point", "1/2 basis point"),
    ],
)
def test_absolute_rate_units(original: str, rewritten: str) -> None:
    from fdre.answering.local_qnli import _percentage_points

    assert _percentage_points(original) == rewritten


def test_retry_explicit_basis_points_only_on_negative_score() -> None:
    from fdre.answering.local_qnli import _check

    calls = []

    def score(question: str, answer: str) -> float:
        calls.append((question, answer))
        return 2.59 if "0.5-percentage-point" in question else -6.11

    question = "How much did a 50-basis-point rise in the discount rate reduce the fair value?"
    answer = "An increase of 0.5% in the discount rate reduced the fair value by $20 million."
    assert _check(question, answer, score) == "pass"
    assert calls == [(question, answer), (question.replace("50-basis", "0.5-percentage"), answer)]
    calls.clear()
    assert _check("What were sales?", "Sales increased by 50 basis points.", score) == (
        "unlikely_answer"
    )
    assert calls[-1][1] == "Sales increased by 0.5 percentage points."
    assert _check(question, answer, lambda *_: None) == "too_long"
    assert _check(question, answer, lambda *_: 0) == "pass"
    assert (
        _check(
            "What was total income after a 50-basis-point hike?",
            "Net income rose by $200 million.",
            score,
        )
        == "change_only"
    )


def test_local_model_identity_checked_before_loading(tmp_path: Path) -> None:
    from fdre.answering.local_qnli import local_relevance

    with pytest.raises(ValueError, match="snapshot"):
        local_relevance(tmp_path)


def test_gguf_backend_selects_cpu_and_never_emits_a_truncated_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys
    from types import SimpleNamespace

    from fdre.evals.filing_reader import load_gguf

    class FakeLlama:
        def __init__(self, **kwargs: Any):
            assert kwargs["n_gpu_layers"] == 0
            assert not kwargs["offload_kqv"]

        def create_chat_completion(self, **kwargs: Any) -> dict[str, Any]:
            assert kwargs["temperature"] == 0 and kwargs["max_tokens"] == 128
            system, user = kwargs["messages"]
            assert system["content"] == "system"
            return {"choices": [{"finish_reason": user["content"], "message": {"content": "{}"}}]}

    monkeypatch.setitem(sys.modules, "llama_cpp", SimpleNamespace(Llama=FakeLlama))
    model = tmp_path / "model.gguf"
    model.touch()
    complete = load_gguf(model)
    assert complete("system", "stop") == "{}"
    assert complete("system", "length") == ""
