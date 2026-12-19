"""Exercise the linguistic decisions without loading a language model."""

from datetime import UTC, date, datetime, timedelta

import pytest

from fdre.research.acquisition_grammar import Arc, Relation, analyze
from fdre.research.temporal_entailment import Passage, verify_acquisition


def tree(spec: str) -> tuple[Arc, ...]:
    result = []
    for item in spec.split():
        word, dep, head = item.split("/")
        result.append(Arc(word, dep, int(head)))
    return tuple(result)


ON = "On/prep/4 that/det/2 date/pobj/0 "
ACTIVE = ON + "BuyerCo/nsubj/4 bought/ROOT/4 TargetCo/dobj/4"
PASSIVE = (
    "TargetCo/nsubjpass/2 was/auxpass/2 bought/ROOT/2 by/agent/2 BuyerCo/pobj/3 "
    "on/prep/2 that/det/7 date/pobj/5"
)


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        (ACTIVE, Relation.PURCHASE),
        (PASSIVE, Relation.PURCHASE),
        (ON + "TargetCo/nsubj/4 bought/ROOT/4 BuyerCo/dobj/4", Relation.CONFLICT),
        (PASSIVE.replace("BuyerCo", "Elsewhere"), Relation.CONFLICT),
        (
            ON + "TargetCo/nsubj/4 merged/ROOT/4 into/prep/4 the/det/7 Company/pobj/5",
            Relation.MERGER,
        ),
        (
            ON + "BuyerCo/nsubj/4 merged/ROOT/4 into/prep/4 TargetCo/pobj/5",
            Relation.CONFLICT,
        ),
        (
            ON + "we/nsubj/4 bought/ROOT/4 all/det/6 shares/dobj/4 of/prep/6 TargetCo/pobj/7",
            Relation.OWNERSHIP,
        ),
        (
            ON + "we/nsubj/4 bought/ROOT/4 some/det/6 shares/dobj/4 of/prep/6 TargetCo/pobj/7",
            Relation.CONFLICT,
        ),
        (
            ON + "we/nsubj/4 acquired/ROOT/4 tools/dobj/4 from/prep/4 TargetCo/pobj/6",
            Relation.CONFLICT,
        ),
        (
            "we/nsubj/1 acquired/ROOT/1 TargetCo/dobj/1 and/cc/1 opened/conj/1 "
            "offices/dobj/4 on/prep/4 that/det/8 date/pobj/6",
            Relation.CONFLICT,
        ),
        (
            ON + "we/nsubj/4 confirmed/ROOT/4 we/nsubj/6 acquired/ccomp/4 TargetCo/dobj/6",
            Relation.CONFLICT,
        ),
    ],
)
def test_subject_object_ownership_and_attachment(sentence: str, expected: Relation) -> None:
    assert analyze(tree(sentence)) == expected


def test_grammar_sees_only_available_date_masked_text_and_cannot_override_nli() -> None:
    filed = datetime(2024, 3, 5, 18, tzinfo=UTC)
    text = "On March 1, 2024 Spring Systems purchased Winter Holdings"
    passage = Passage(text, filed, "filing")
    calls = []

    def parse(sentence: str) -> tuple[Arc, ...]:
        calls.append(sentence)
        return tree(ACTIVE.replace("bought", "purchased"))

    def read(source: Passage, day: date, instant: datetime, supported: bool = True) -> str:
        result = verify_acquisition(
            "Winter Holdings",
            day,
            instant,
            [source],
            scoped_buyer="Spring Systems",
            confirm_completion=lambda _: supported,
            parse=parse,
        )
        assert result.citation == ("filing" if result.verdict != "unknown" else None)
        return result.verdict

    close = date(2024, 3, 1)
    assert read(passage, close, filed - timedelta(seconds=1)) == "unknown"
    assert read(Passage(text.replace("March 1", "March 8"), filed, None), close, filed) == "unknown"
    assert not calls
    assert read(passage, close, filed, False) == "unknown"
    assert read(passage, close, filed) == "yes"
    assert read(passage, close - timedelta(days=1), filed) == "no"
    earlier = Passage(text.replace("March 1", "February 29"), filed, "filing")
    assert read(earlier, close, filed) == "yes"
    assert calls == ["On that date BuyerCo purchased TargetCo"] * 4


@pytest.mark.parametrize(
    "sentence",
    [
        ON
        + "we/nsubj/4 bought/ROOT/4 all/det/7 preferred/amod/7 shares/dobj/4 "
        "of/prep/7 TargetCo/pobj/8",
        ON + "we/nsubj/4 assumed/ROOT/4 temporary/amod/6 control/dobj/4 of/prep/6 TargetCo/pobj/7",
        ON + "we/nsubj/4 acquired/ROOT/4 20/nummod/6 percent/dobj/4 of/prep/6 TargetCo/pobj/7",
        ON + "we/nsubj/4 acquired/ROOT/4 500/nummod/6 shares/dobj/4 of/prep/6 TargetCo/pobj/7",
        ON
        + "Apex/nsubj/4 completed/ROOT/4 its/poss/6 acquisition/dobj/4 of/prep/6 TargetCo/pobj/7",
        ON
        + "we/nsubj/4 completed/ROOT/4 diligence/dobj/4 and/cc/4 acquired/conj/4 TargetCo/dobj/7",
    ],
)
def test_conflict_overrides_the_existing_reader(sentence: str) -> None:
    assert analyze(tree(sentence), "Summit") == Relation.CONFLICT


def test_ownership_negation_is_scoped_to_the_relative_clause() -> None:
    sentence = (
        ON + "we/nsubj/4 purchased/ROOT/4 the/det/6 shares/dobj/4 of/prep/6 "
        "TargetCo/pobj/7 that/dobj/13 we/nsubj/13 did/aux/13 not/neg/13 own/relcl/6"
    )
    assert analyze(tree(sentence)) == Relation.REMAINDER
    assert analyze(tree(sentence.replace("not/neg/13", "not/neg/4"))) != Relation.REMAINDER


@pytest.mark.parametrize("verb", ["purchased", "acquired", "bought"])
def test_the_grammar_cannot_drop_exceptions_or_approximate_dates(verb: str) -> None:
    filed = datetime(2024, 3, 5, tzinfo=UTC)
    for tail in ("except two", "at the latest", "or the following day"):
        source = Passage(f"On March 1, 2024, we {verb} Orbit, {tail}.", filed, "filing")
        result = verify_acquisition(
            "Orbit",
            date(2024, 2, 29),
            filed,
            [source],
            scoped_buyer="Summit",
            confirm_completion=lambda _: pytest.fail("qualification ignored"),
            parse=lambda _: tree(ACTIVE),
        )
        assert result.verdict == "unknown" and result.citation is None
