import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from fdre.ingestion.import_budget import measure_import_usage, projected_spend_cents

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


USAGE_URL = "https://console.neon.tech/api/v2/consumption_history/v2/projects"
START = datetime(2027, 1, 2, 9, 47, tzinfo=UTC)


def _hour(hour: int, day: datetime = START, **metrics: int) -> dict[str, object]:
    start = day.replace(hour=0, minute=0) + timedelta(hours=hour)
    return {
        "timeframe_start": start.isoformat(),
        "timeframe_end": (start + timedelta(hours=1)).isoformat(),
        "metrics": [{"metric_name": name, "value": value} for name, value in metrics.items()],
    }


def _report(end: datetime) -> str:
    return measure_import_usage(
        org_id="org-private",
        project_id="example-project",
        api_key="secret-token",
        started_at=START,
        completed_at=end,
    )


def _period(*hours: dict[str, object]) -> dict[str, object]:
    return {"period_plan": "launch", "consumption": hours}


@respx.mock
def test_usage_includes_idle_hour_but_excludes_adjacent_traffic() -> None:
    period = _period(
        _hour(8, root_branch_bytes_month=10_000_000, compute_unit_seconds=7200),
        _hour(9, root_branch_bytes_month=10_050_000, compute_unit_seconds=450),
        _hour(
            10,
            root_branch_bytes_month=10_200_000,
            compute_unit_seconds=450,
            public_network_transfer_bytes=1_200_000,
        ),
        _hour(11, root_branch_bytes_month=10_200_000, public_network_transfer_bytes=9_000_000),
    )
    body = {"projects": [{"project_id": "example-project", "periods": [period]}]}
    route = respx.get(USAGE_URL).respond(json=body)
    report = _report(START.replace(minute=58))
    assert route.call_count == 1
    request = route.calls[0].request
    assert request.headers["authorization"] == "Bearer secret-token"
    assert request.url.params["org_id"] == "org-private"
    assert request.url.params["project_ids"] == "example-project"
    assert request.url.params["granularity"] == "hourly"
    assert datetime.fromisoformat(request.url.params["from"]) == START.replace(hour=8, minute=0)
    assert datetime.fromisoformat(request.url.params["to"]) == START.replace(hour=12, minute=0)
    assert "0.2500 CU-hours" in report and "$0.0265" in report
    assert "1.20 MB" in report and "+148.80 MB" in report
    assert "$0.0521" in report and "$0.29" in report and "other" in report.lower()
    assert all(value not in report for value in ("org-private", "example-project", "secret-token"))


@respx.mock
def test_usage_accepts_omitted_idle_metrics_and_no_extra_hour_at_exact_boundary() -> None:
    period = _period(
        _hour(8, root_branch_bytes_month=100_000),
        _hour(9, root_branch_bytes_month=100_000, compute_unit_seconds=90),
        _hour(10, root_branch_bytes_month=99_000),
    )
    route = respx.get(USAGE_URL).respond(
        json={"projects": [{"project_id": "example-project", "periods": [period]}]}
    )
    report = _report(START.replace(minute=55))
    assert "0.0250 CU-hours" in report and "0.00 MB" in report
    assert "-0.74 MB" in report and "$0.0000" in report
    assert datetime.fromisoformat(route.calls[0].request.url.params["to"]) == START.replace(
        hour=11, minute=0
    )


@respx.mock
def test_storage_hour_uses_fixed_billing_units_across_months() -> None:
    start = datetime(2027, 2, 1, tzinfo=UTC)
    periods = [
        _period(
            _hour(0, start, root_branch_bytes_month=1_000_000, compute_unit_seconds=80),
            _hour(1, start, root_branch_bytes_month=1_000_000),
        ),
        _period(_hour(-1, start, root_branch_bytes_month=1_000_000)),
    ]
    respx.get(USAGE_URL).respond(
        json={"projects": [{"project_id": "example-project", "periods": periods}]}
    )
    report = measure_import_usage(
        org_id="org-private",
        project_id="example-project",
        api_key="secret-token",
        started_at=start,
        completed_at=start + timedelta(minutes=5),
    )
    assert "+0.00 MB" in report


@pytest.mark.parametrize(
    "invalid",
    [
        _hour(9, root_branch_bytes_month=1),
        _hour(9, compute_unit_seconds=1),
        _hour(9, root_branch_bytes_month=1, compute_unit_seconds=-1),
        _hour(8, root_branch_bytes_month=1, compute_unit_seconds=1),
        _hour(9, root_branch_bytes_month=1, compute_unit_seconds=1)
        | {"timeframe_end": START.isoformat()},
    ],
)
@respx.mock
def test_usage_rejects_incomplete_or_conflicting_buckets(invalid: dict[str, object]) -> None:
    period = _period(
        _hour(8, root_branch_bytes_month=1, compute_unit_seconds=1),
        invalid,
        _hour(10, root_branch_bytes_month=1, compute_unit_seconds=1),
    )
    respx.get(USAGE_URL).respond(
        json={"projects": [{"project_id": "example-project", "periods": [period]}]}
    )
    with pytest.raises(ValueError):
        _report(START.replace(minute=50))


@respx.mock
def test_usage_does_not_leak_billing_or_project_details_on_failure() -> None:
    respx.get(USAGE_URL).mock(
        side_effect=[
            httpx.Response(403, text="secret-token"),
            httpx.Response(
                200, json={"projects": [{"project_id": "other-project", "periods": []}]}
            ),
        ]
    )
    for _ in range(2):
        with pytest.raises(ValueError) as failure:
            _report(START.replace(minute=50))
        assert all(
            value not in str(failure.value)
            for value in ("secret-token", "example-project", "other-project", "org-private")
        )
