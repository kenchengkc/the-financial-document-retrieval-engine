from datetime import UTC, date, datetime, timedelta

import pytest

from fdre.research.temporal_entailment import Passage, verify_acquisition

FILED = datetime(2023, 10, 24, 20, 7, 40, tzinfo=UTC)
CLOSED = date(2023, 10, 13)
BEFORE = CLOSED - timedelta(days=1)
REPORT = Passage("On October 13, 2023, we completed our acquisition of Orbit.", FILED, "report")


def test_event_date_and_publication_time_are_independent() -> None:
    early = FILED - timedelta(seconds=1)
    for by in (BEFORE, CLOSED):
        hidden = verify_acquisition("Orbit", by, early, [REPORT])
        assert hidden.verdict == "unknown"
        assert hidden.citation is None
        assert "October" not in hidden.reason
    assert verify_acquisition("Orbit", BEFORE, FILED, [REPORT]).verdict == "no"
    confirmed = verify_acquisition("Orbit", CLOSED, FILED, [REPORT])
    assert confirmed.verdict == "yes"
    assert confirmed.citation == "report"
    assert verify_acquisition("Orbit", CLOSED, FILED, []).verdict == "unknown"


@pytest.mark.parametrize(
    "text",
    [
        "On October 13, 2023, we planned to acquire Orbit.",
        "We expected to close the acquisition of Orbit on October 13, 2023.",
        "We had not completed our acquisition of Orbit on October 13, 2023.",
        "On October 13, 2023, we completed our acquisition of Orbitron.",
        "We acquired Orbit on October 13, 2023, or October 15, 2023.",
        "We acquired Orbit on February 30, 2023.",
        "We acquired Orbit on December 31, 2023.",
    ],
)
def test_unresolved_evidence_cannot_establish_a_closing_date(text: str) -> None:
    result = verify_acquisition("Orbit", CLOSED, FILED, [Passage(text, FILED, "test")])
    assert (result.verdict, result.citation) == ("unknown", None)


def test_paraphrases_agree_but_conflicting_dates_require_abstention() -> None:
    other = Passage("The acquisition of Orbit closed on October 13, 2023.", FILED, "other")
    conflict = Passage("We acquired Orbit on October 12, 2023.", FILED, "conflict")
    assert verify_acquisition("Orbit", CLOSED, FILED, [other]).verdict == "yes"
    assert verify_acquisition("Orbit", BEFORE, FILED, [conflict]).verdict == "yes"
    for ordered in ([conflict, REPORT], [REPORT, conflict]):
        assert verify_acquisition("Orbit", BEFORE, FILED, ordered).verdict == "unknown"
    with pytest.raises(ValueError, match="timezone"):
        verify_acquisition("Orbit", CLOSED, FILED.replace(tzinfo=None), [REPORT])


@pytest.mark.parametrize(
    "text",
    [
        "On October 13, 2023, we announced that we had acquired Orbit.",
        "On October 13, 2023, we hadn't completed our acquisition of Orbit.",
        "On October 13, 2023, we acquired Orbit's office building.",
        "On October 13, 2023, we acquired Mars. We previously acquired Orbit.",
        "We acquired Orbit. We opened a new office on October 13, 2023.",
        "We acquired Orbit and announced the news on October 13, 2023.",
        "On October 13, 2023, we acquired shares of Orbit, representing a 5% stake.",
        "On October 13, 2023, we acquired Orbit shares in the open market.",
        "On October 13, 2023, we acquired Mars and signed an agreement to acquire Orbit.",
    ],
)
def test_date_must_describe_the_target_acquisition(text: str) -> None:
    passages = [Passage(text, FILED, "test")]
    assert verify_acquisition("Orbit", CLOSED, FILED, passages).verdict == "unknown"
    assert verify_acquisition("Orbit", CLOSED, FILED, passages, date_only=True).verdict == "yes"


def test_seconds_and_calendar_days_use_the_filing_clock() -> None:
    # The UTC date has advanced, but it is still October 12 in New York.
    early = datetime(2023, 10, 13, 1, 30, tzinfo=UTC)
    future = Passage(REPORT.text, early, "early")
    assert verify_acquisition("Orbit", CLOSED, FILED, [future]).verdict == "unknown"
    with pytest.raises(ValueError, match="timezone"):
        Passage(REPORT.text, FILED.replace(tzinfo=None), "invalid")


@pytest.mark.parametrize("quantity", ["all of the outstanding", "the remaining"])
def test_full_share_purchases_can_establish_a_closing_date(quantity: str) -> None:
    text = f"On October 13, 2023, we completed the acquisition of {quantity} shares of Orbit."
    result = verify_acquisition("Orbit", CLOSED, FILED, [Passage(text, FILED, "filing")])
    assert (result.verdict, result.citation) == ("yes", "filing")


def test_event_classifier_is_independent_of_both_dates() -> None:
    premises = []

    def confirm(masked: str) -> bool:
        premises.append(masked)
        return True

    source = Passage("On October 13, 2023, we bought 100% of Orbit.", FILED, "first")
    earlier = Passage("On October 12, 2023, we bought 100% of Orbit.", FILED, None)
    assert verify_acquisition("Orbit", CLOSED, FILED, [source]).verdict == "unknown"
    for by, passage, verdict in (
        (BEFORE, source, "no"),
        (CLOSED, source, "yes"),
        (BEFORE, earlier, "yes"),
        (CLOSED, earlier, "yes"),
    ):
        result = verify_acquisition("Orbit", by, FILED, [passage], confirm_completion=confirm)
        assert (result.verdict, result.citation) == (verdict, passage.accession)
    assert premises == ["On that date, we bought 100% of Orbit."] * 4
    assert (
        verify_acquisition(
            "Orbit", CLOSED, FILED, [source, earlier], confirm_completion=confirm
        ).verdict
        == "unknown"
    )
    assert (
        verify_acquisition(
            "Orbit", CLOSED, FILED, [REPORT], confirm_completion=lambda _: False
        ).verdict
        == "unknown"
    )


def test_event_classifier_never_reads_ineligible_evidence() -> None:
    def forbidden(_: str) -> bool:
        pytest.fail("ineligible evidence reached the model")

    early = verify_acquisition(
        "Orbit", CLOSED, FILED - timedelta(seconds=1), [REPORT], confirm_completion=forbidden
    )
    assert early.verdict == "unknown" and early.citation is None
    for text in (
        "On October 12, 2023, we signed a definitive agreement to buy Orbit.",
        "On October 12, 2023, we bought a 5% stake in Orbit.",
        "We expect to complete the acquisition of Orbit on October 12, 2023.",
        "We did not acquire Orbit on October 12, 2023.",
        "We bought Orbit on October 12, 2023, or October 15, 2023.",
        "We acquired Orbit. We opened a facility on October 12, 2023.",
        "We acquired Orbit. Integration began on October 12, 2023.",
        "On October 12, 2023, work began. Orbit was acquired earlier.",
        "By October 12, 2023, we had completed the acquisition of Orbit.",
        "As of October 12, 2023, we had acquired Orbit.",
        "We acquired Orbit on or before October 12, 2023.",
        "We acquired Orbit shares in the open market on October 12, 2023.",
        "On October 12, 2023, we acquired shares of Orbit.",
        "We acquired Orbit on 2023-08-10 and opened a facility on October 12, 2023.",
        "On October 12, 2023, we acquired Orbitron.",
        "We acquired Orbit on October 31, 2023.",
        "We bought Orbit last year.",
    ):
        result = verify_acquisition(
            "Orbit", CLOSED, FILED, [Passage(text, FILED, "test")], confirm_completion=forbidden
        )
        assert result.verdict == "unknown" and result.citation is None


@pytest.mark.parametrize(
    "text",
    [
        "Effective October 13, 2023, we completed our acquisition of Orbit.",
        "The closing of the Orbit acquisition occurred on October 13, 2023.",
        "On October 13, 2023, we acquired Orbit subject to purchase price adjustments.",
        "On October 13, 2023, U.S. Holdings acquired Orbit Co. Inc.",
        "The acquisition of Orbit by J. A. Smith closed on October 13, 2023.",
        "On October 13, 2023, upon completion of the acquisition of Orbit, we ran Orbit's work.",
        "On October 13, 2023, we acquired Orbit via a share purchase agreement.",
        "We acquired the remaining 55% interest in Orbit on October 13, 2023.",
        "We acquired Orbit on October 13, 2023, for $10 million.",
        "Orbit was acquired on October 13, 2023 and contributed $5 million in sales.",
    ],
)
def test_revised_reader_accepts_more_exact_closing_statements(text: str) -> None:
    masked = []

    def confirm(passage: str) -> bool:
        masked.append(passage)
        return True

    source = Passage(text, FILED, "report")
    for by, expected in ((BEFORE, "no"), (CLOSED, "yes")):
        result = verify_acquisition(
            "Orbit", by, FILED, [source], confirm_completion=confirm, expanded=True
        )
        assert (result.verdict, result.event_date, result.citation) == (expected, CLOSED, "report")
    assert masked == [text.replace("October 13, 2023", "that date")] * 2


@pytest.mark.parametrize(
    "text",
    [
        "We bought a 55% interest in Orbit on October 13, 2023.",
        "On October 13, 2023, we completed the acquisition of Orbit's office.",
        "On October 13, 2023, we completed the acquisition of Orbit shares.",
        "Effective October 13, 2023, we signed a share purchase agreement to acquire Orbit.",
        "On October 13, 2023, we acquired a 5% stake in Orbit via a share purchase agreement.",
        "We agreed to buy the remaining 55% interest in Orbit on October 13, 2023.",
        "We acquired Orbit. Integration started on October 13, 2023.",
        "We acquired Orbit on October 13, 2023, or in the next quarter.",
        "We acquired Orbit on October 13, 2023, for $1 million, subject to approval.",
        "We sold Orbit, which we acquired in 2020, on October 13, 2023, for $10 million.",
        "We acquired Summit on October 13, 2023, for Orbit.",
        "On October 13, 2023, we expanded our partnership with Orbit.",
        "We acquired Orbit by October 13, 2023.",
    ],
)
def test_revised_reader_still_rejects_ambiguous_closings(text: str) -> None:
    result = verify_acquisition(
        "Orbit",
        CLOSED,
        FILED,
        [Passage(text, FILED, "report")],
        confirm_completion=lambda _: pytest.fail("ineligible evidence reached the classifier"),
        expanded=True,
    )
    assert (result.verdict, result.event_date, result.citation) == ("unknown", None, None)
