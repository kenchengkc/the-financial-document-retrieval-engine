"""Estimate Neon invoice costs before opening a connection for a weekly import."""

import re
from calendar import monthrange
from datetime import UTC, datetime, timedelta
from math import ceil
from typing import Literal

import httpx
from pydantic import AwareDatetime, BaseModel, Field

MONTHLY_LIMIT_CENTS = 1_000
# Five-Saturday estimate in docs/evaluations/weekly_filings.md, rounded up per run.
IMPORT_CENTS = 29
BILLING_DELAY = timedelta(hours=2)
MAX_AGE = timedelta(hours=6)


class _Invoice(BaseModel):
    current_usage_cents: int = Field(strict=True, gt=0)
    usage_observed_at: AwareDatetime
    period_ends_at: AwareDatetime


def fetch_invoice(*, org_id: str, api_key: str) -> str:
    """Read the current invoice from Neon without waking database compute."""
    if not re.fullmatch(r"org-[a-z0-9-]+", org_id) or not api_key.strip():
        raise ValueError("Missing Neon organization or billing key")
    response = httpx.get(
        f"https://console.neon.tech/api/v2/organizations/{org_id}/billing/spending_limit",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=10,
    )
    response.raise_for_status()
    return response.text


def projected_spend_cents(snapshot: str, *, now: datetime) -> int:
    """Project the current invoice at its observed pace plus remaining Saturday runs."""
    invoice = _Invoice.model_validate_json(snapshot, strict=True)
    start = datetime(now.year, now.month, 1, tzinfo=UTC)
    days = monthrange(now.year, now.month)[1]
    end = start + timedelta(days=days)
    if invoice.period_ends_at != end or not now - MAX_AGE <= invoice.usage_observed_at <= now:
        raise ValueError("Neon billing snapshot is stale or outside the current period")

    # The invoice may omit the most recent two hours. Count only the time covered.
    elapsed = invoice.usage_observed_at - start - BILLING_DELAY
    if elapsed < timedelta(hours=1):
        raise ValueError("Too little Neon billing history for this month")
    projected = ceil(
        invoice.current_usage_cents * (end - start).total_seconds() / elapsed.total_seconds()
    )
    saturdays = sum(1 for day in range(now.day, days + 1) if start.replace(day=day).weekday() == 5)
    return projected + saturdays * IMPORT_CENTS


class _Metric(BaseModel):
    metric_name: str
    value: int = Field(ge=0)


class _Hour(BaseModel):
    timeframe_start: AwareDatetime
    timeframe_end: AwareDatetime
    metrics: list[_Metric]


class _Period(BaseModel):
    period_plan: Literal["launch"]
    consumption: list[_Hour]


class _Project(BaseModel):
    project_id: str
    periods: list[_Period]


class _History(BaseModel):
    projects: list[_Project]


def measure_import_usage(
    *, org_id: str, project_id: str, api_key: str, started_at: datetime, completed_at: datetime
) -> str:
    """Compare complete hours around the import without opening a database connection."""
    if (
        not re.fullmatch(r"org-[a-z0-9-]+", org_id)
        or not re.fullmatch(r"[a-z0-9-]{1,60}", project_id)
        or not api_key.strip()
        or started_at.utcoffset() is None
        or completed_at.utcoffset() is None
        or started_at > completed_at
    ):
        raise ValueError("Invalid Neon project credentials or import times")
    hour = timedelta(hours=1)
    start = started_at.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    idle_end = completed_at.astimezone(UTC) + timedelta(minutes=5)
    end = start + ceil((idle_end - start) / hour) * hour
    storage = "root_branch_bytes_month"
    compute = "compute_unit_seconds"
    transfer = "public_network_transfer_bytes"
    try:
        response = httpx.get(
            "https://console.neon.tech/api/v2/consumption_history/v2/projects",
            params={
                "org_id": org_id,
                "project_ids": project_id,
                "from": (start - hour).isoformat(),
                "to": (end + hour).isoformat(),
                "granularity": "hourly",
                "metrics": f"{storage},{compute},{transfer}",
            },
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=10,
        )
        response.raise_for_status()
        (project,) = _History.model_validate_json(response.content, strict=True).projects
    except (httpx.HTTPError, ValueError):
        raise ValueError("Could not verify Neon hourly usage") from None
    if project.project_id != project_id:
        raise ValueError("Unexpected Neon project")

    buckets = sorted(
        (row for period in project.periods for row in period.consumption),
        key=lambda row: row.timeframe_start,
    )
    if len(buckets) != (end - start) // hour + 2:
        raise ValueError("Incomplete Neon hourly coverage")
    usage: list[dict[str, int]] = []
    for i, row in enumerate(buckets, start=-1):
        metrics = {item.metric_name: item.value for item in row.metrics}
        if (
            row.timeframe_start != start + i * hour
            or row.timeframe_end != row.timeframe_start + hour
            or len(metrics) != len(row.metrics)
            or not metrics.get(storage)
        ):
            raise ValueError("Invalid Neon hourly coverage")
        usage.append(metrics)
    cu_hours = sum(row.get(compute, 0) for row in usage[1:-1]) / 3600
    if not cu_hours:
        raise ValueError("Neon has not reported compute for the import")
    before = usage[0].get(compute, 0) / 3600
    after = usage[-1].get(compute, 0) / 3600
    egress = sum(row.get(transfer, 0) for row in usage[1:-1]) / 1e6
    # Neon reports byte-hours divided by 744, even in shorter calendar months.
    growth = (usage[-1][storage] - usage[0][storage]) * 744 / 1e9
    monthly = max(0, growth) * 0.35
    compute_cost = cu_hours * 0.106
    return (
        "### Neon usage around the filing import\n\n"
        f"{start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M} UTC includes other project activity.\n\n"
        f"- Compute used {cu_hours:.4f} CU-hours (${compute_cost:.4f} at Launch rates). "
        f"The hours before and after used {before:.4f} and {after:.4f} CU-hours.\n"
        f"- Public network transfer was {egress:.2f} MB.\n"
        f"- Root storage changed by {growth * 1000:+.2f} MB between the hours before and after "
        f"the import, adding an estimated ${monthly:.4f} per 31 days.\n"
        f"- Compute plus 31 days of added storage comes to ${compute_cost + monthly:.4f} "
        f"against the ${IMPORT_CENTS / 100:.2f} allowance.\n"
    )
