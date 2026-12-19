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
