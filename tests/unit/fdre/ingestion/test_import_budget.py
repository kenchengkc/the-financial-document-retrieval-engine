import json
from datetime import UTC, datetime, timedelta

import pytest

from fdre.ingestion.import_budget import projected_spend_cents

SATURDAY = datetime(2027, 1, 16, 15, tzinfo=UTC)
INVOICE = {
    "usage_observed_at": "2027-01-16T14:00:00Z",
    "current_usage_cents": 456,
    "period_ends_at": "2027-02-01T00:00:00Z",
}


def test_forecast_allows_for_two_hours_of_billing_delay_and_every_remaining_saturday() -> None:
    # Halfway through January, including the delay. Three imports left.
    assert projected_spend_cents(json.dumps(INVOICE), now=SATURDAY) == 456 * 2 + 3 * 29
    slightly_earlier = INVOICE | {"usage_observed_at": "2027-01-16T13:59:00Z"}
    assert projected_spend_cents(json.dumps(slightly_earlier), now=SATURDAY) == 1000
    higher = INVOICE | {"current_usage_cents": 457}
    assert projected_spend_cents(json.dumps(higher), now=SATURDAY) == 1001


@pytest.mark.parametrize(
    "change",
    [
        {"usage_observed_at": None},
        {"usage_observed_at": "2027-01-16T14:00:00"},
        {"usage_observed_at": "2027-01-16T16:00:00Z"},
        {"usage_observed_at": "2027-01-16T08:00:00Z"},
        {"period_ends_at": "2027-03-01T00:00:00Z"},
        {"current_usage_cents": None},
        {"current_usage_cents": -1},
        {"current_usage_cents": True},
        {"current_usage_cents": 0.1},
        {"current_usage_cents": "1"},
    ],
)
def test_invalid_invoice_never_authorizes_import(change: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        projected_spend_cents(json.dumps(INVOICE | change), now=SATURDAY)


def test_first_and_last_saturday_of_a_leap_month() -> None:
    for day, remaining in [(1, 5), (29, 1)]:
        now = datetime(2020, 2, day, 9, tzinfo=UTC)
        data = {
            "period_ends_at": "2020-03-01T00:00:00Z",
            "usage_observed_at": (now - timedelta(hours=1)).isoformat(),
            "current_usage_cents": (day - 1) * 24 + 6,
        }
        assert projected_spend_cents(json.dumps(data), now=now) == 29 * 24 + remaining * 29


def test_do_not_extrapolate_before_the_first_billable_hour() -> None:
    with pytest.raises(ValueError):
        projected_spend_cents(
            json.dumps(INVOICE | {"usage_observed_at": "2027-01-01T02:00:00Z"}),
            now=datetime(2027, 1, 1, 3, tzinfo=UTC),
        )
