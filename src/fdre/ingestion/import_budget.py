"""Estimate Neon invoice costs before opening a connection for a weekly import."""

import re
from calendar import monthrange
from datetime import UTC, datetime, timedelta
from math import ceil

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
