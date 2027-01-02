"""Offline behavior of the local reader, independent of model weights."""

from __future__ import annotations

import json

import pytest

from fdre.citations.verifier import CitationVerifier
from fdre.retrieval.query import RetrievalCandidate


def _sources() -> list[RetrievalCandidate]:
    return [
        RetrievalCandidate(chunk_id=72, text="Net sales were $45 million.", metadata={}),
        RetrievalCandidate(
            chunk_id=18,
            text="Net income was $14 million.",
            metadata={"ticker": "ABC", "filing_date": "2025-02-05"},
        ),
    ]


def test_model_source_is_relative_to_the_actual_prompt_not_a_database_id() -> None:
    from fdre.evals.filing_reader import FilingReader

    def generate(system: str, message: str) -> str:
        prompt = json.loads(message)
        source = next(s for s in prompt["passages"] if "income" in s["text"])
        return json.dumps({"source": source["source"], "claim": "ABC earned $14 million."})

    result = FilingReader(generate).generate("How much did ABC earn?", _sources())
    assert result.answer_text == "ABC earned $14 million."
    assert len(result.claims) == 1
    assert result.claims[0].citation_chunk_ids == [18]
    assert result.claims[0].citation_text == "Net income was $14 million."
    assert CitationVerifier().verify(result.claims, _sources()).valid


@pytest.mark.parametrize(
    "output",
    [
        "{}",
        "I cannot answer.",
        json.dumps({"claim": chr(0xD800), "source": 1}),
        '{"source": true, "claim":"yes"}',
        '{"source": 0, "claim":"yes"}',
        '{"source": 18, "claim":"yes"}',
        '{"source": 2, "claim":" "}',
        '{"source": 2, "claim":"first","claim":"second"}',
        '{"source": 1, "source": 2, "claim":"yes"}',
        '{"source": 1, "claim":"yes", "citation_text":"made up"}',
        '{"source": 2, "claim":"yes"} plus material outside the citation',
    ],
)
def test_decline_bad_or_unattributed_model_output(output: str) -> None:
    from fdre.evals.filing_reader import FilingReader

    result = FilingReader(lambda *_: output).generate("What was net income?", _sources())
    assert result.answer_text == ""
    assert result.claims == []
    assert result.abstention_reason


def test_checked_reader_repairs_wrong_pointer_only_with_unique_same_filing_support() -> None:
    from fdre.evals.filing_reader import FilingReader

    claim = "There were 2,409,898,936 common shares outstanding on February 6, 2026."
    cover = "On February 6, 2026, there were 2,409,898,936 shares of common stock outstanding."
    ipo = "The IPO resulted in the issuance of 198,734,444 common shares."
    reader = FilingReader(
        lambda *_: json.dumps({"claim": claim, "source": 1}),
        predict=lambda *_: (0.01, 0.98, 0.01),
    )

    def passage(key: int, filing: str, text: str) -> RetrievalCandidate:
        return RetrievalCandidate(
            chunk_id=key,
            text=text,
            metadata={"accession_number": filing, "ticker": "JNJ", "company_name": "J&J"},
        )

    original = passage(4, "one", ipo)
    wrong_period = passage(7, "two", cover)
    correct = passage(9, "one", cover)
    assert not reader.generate("Shares?", [original, wrong_period]).claims
    result = reader.generate("Shares?", [original, wrong_period, correct])
    assert result.answer_text == claim
    assert result.claims[0].citation_chunk_ids == [9]
    assert result.claims[0].citation_text == cover
    assert not reader.generate("Shares?", [original, correct, passage(11, "one", cover)]).claims


@pytest.mark.parametrize(
    "claim,source",
    [
        ("The rate was 75%.", "The rate was .75%."),
        ("The increase was EUR 15 million.", "The increase was USD 15 million."),
        ("The increase was $15 million.", "The increase was C$15 million."),
        ("Sales were $15B.", "Sales were $15M."),
        ("Rates rose by 10 percentage points.", "Rates rose by 10 basis points."),
        ("Net sales rose to $12 billion.", "Net sales rose to $12 million."),
        ("Net sales rose to $12 million.", "Net sales rose to $112 million."),
        ("Net sales rose to $12 million.", "Net sales rose to $12.5 million."),
        ("Net sales rose by 7%.", "Net sales rose by $7 million."),
        ("Net income was $1.2 million.", "Net income was -$1.2 million."),
        ("Net income was $1.2 million.", "Net income was ($1.2 million)."),
        ("Net income was $1.2 million.", "Net income was €1.2 million."),
        ("An income tax expense of $103 million.", "An income tax benefit of $103 million."),
        ("A net loss of $3 million.", "The company had net income of $3 million."),
        ("Revenue rose by $34 million.", "Revenue fell by $34 million."),
        ("Sales in 2024 were $1 billion.", "Sales in 2025 were $1 billion."),
    ],
)
def test_changed_amount_unit_or_polarity_blocks_a_confident_model(claim: str, source: str) -> None:
    from fdre.evals.filing_reader import FilingReader

    reader = FilingReader(
        lambda *_: json.dumps({"claim": claim, "source": 1}),
        predict=lambda *_: (0.01, 0.98, 0.01),
    )
    result = reader.generate(
        "What changed?", [RetrievalCandidate(chunk_id=1, text=source, metadata={})]
    )
    assert not result.claims


@pytest.mark.parametrize("probabilities", [(0.1, 0.8, 0.1), (0.99, 0.01, 0.0)])
def test_no_numeric_mismatch_still_requires_entailment(
    probabilities: tuple[float, float, float],
) -> None:
    from fdre.evals.filing_reader import FilingReader

    reader = FilingReader(
        lambda *_: '{"claim": "The acquisition closed.", "source": 1}',
        predict=lambda *_: probabilities,
    )
    assert not reader.generate("Did it close?", _sources()).claims


def test_normalized_values_and_verified_issuer_can_support_a_paraphrase() -> None:
    from fdre.evals.filing_reader import FilingReader

    reader = FilingReader(
        lambda *_: '{"claim": "ABC repaid $1.0 billion of 2.4% notes.", "source": 1}',
        predict=lambda p, h: (0.01, 0.98, 0.01) if "ABC" in p else (0.0, 0.0, 1.0),
    )
    result = reader.generate(
        "How much was repaid?",
        [
            RetrievalCandidate(
                chunk_id=42,
                text="We repaid $ 1 billion of 2.40 % notes.",
                metadata={"ticker": "ABC"},
            )
        ],
    )
    assert result.claims[0].citation_chunk_ids == [42]


def test_check_an_individual_sentence_instead_of_an_unrelated_long_paragraph() -> None:
    from fdre.evals.filing_reader import FilingReader
    from fdre.evals.local_nli import ContextTooLongError

    def predict(premise: str, claim: str) -> tuple[float, float, float]:
        if len(premise) > 400:
            raise ContextTooLongError
        if "repayment" in premise:
            return (0.0, 0.99, 0.01)
        return (0.0, 0.02, 0.98)

    reader = FilingReader(
        lambda *_: '{"claim": "ABC repaid $75 million.", "source": 1}', predict=predict
    )
    disclosure = "The repayment totaled $75 million."
    surrounding = "We may incur losses. " * 60
    passage = RetrievalCandidate(chunk_id=1, text=surrounding + disclosure, metadata={})
    assert reader.generate("How much?", [passage]).claims[0].citation_text == passage.text
    passage.text = "There was a repayment. The acquisition cost $75 million."
    assert not reader.generate("How much?", [passage]).claims
    passage.text = "Long " * 200 + disclosure
    assert not reader.generate("How much?", [passage]).claims


def test_respectively_binds_the_amount_to_its_year_even_when_the_model_agrees() -> None:
    from fdre.evals.filing_reader import FilingReader

    disclosure = (
        "We recorded an income tax benefit of $103 million and an income tax provision of "
        "$381 million in 2025 and 2024, respectively, representing rates of (2.5%) and 19%."
    )
    evidence = [RetrievalCandidate(chunk_id=16, text=disclosure, metadata={})]
    for claim, ok in [
        ("We recorded a tax benefit of $103 million in 2025.", True),
        ("We recorded a tax provision of $381 million in 2024.", True),
        ("We recorded a tax provision of $381 million in 2025.", False),
        (
            "A tax benefit of $103 million and a tax provision of $381 million occurred in 2025.",
            False,
        ),
        ("Tax costs were $381 million and $103 million in 2025 and 2024, respectively.", False),
    ]:
        reader = FilingReader(
            lambda *_, text=claim: json.dumps({"claim": text, "source": 1}),
            predict=lambda *_: (0.0, 0.999, 0.001),
        )
        assert bool(reader.generate("What was the tax?", evidence).claims) is ok, claim


@pytest.mark.parametrize(
    ("claim", "evidence"),
    [
        (
            "Earnings were $35 million in 2023.",
            "Earnings were $35 million in 2024 and $26 million in 2023.",
        ),
        (
            "Operating margins were 26% in 2024.",
            "Operating margins were 35% and 26% in 2024 and 2023, respectively.",
        ),
        (
            "Total employees were 26 in 2024.",
            "Total employees were 35 and 26 in 2024 and 2023, respectively.",
        ),
        ("Operating profit was $1.2 million.", "Operating loss was $1.2 million."),
    ],
)
def test_rejects_wrong_year_even_with_confident_entailment(claim: str, evidence: str) -> None:
    from fdre.evals.filing_reader import FilingReader

    reader = FilingReader(
        lambda *_: json.dumps({"source": 1, "claim": claim}),
        predict=lambda *_: (0.01, 0.96, 0.03),
    )
    passage = RetrievalCandidate(chunk_id=1, text=evidence, metadata={})
    assert not reader.generate("What did they report?", [passage]).claims
