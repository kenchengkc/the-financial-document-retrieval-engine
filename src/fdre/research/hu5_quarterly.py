"""Check both 10-Q comparisons behind each frozen HU-5 raw score."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from fdre.research.hu5_filing_snapshot import FrozenHU5Filing
from fdre.research.panel import RiskChangeMetrics


@dataclass(frozen=True, slots=True)
class QuarterlyChain:
    current: FrozenHU5Filing
    prior: FrozenHU5Filing
    earlier: FrozenHU5Filing
    current_offset_days: int
    prior_offset_days: int
    current_outside: bool
    prior_outside: bool
    current_churn: float
    prior_churn: float
    empty_comparison: bool

    @property
    def score(self) -> float:
        """Negative acceleration, before membership and sector adjustments."""
        return -(self.current_churn - self.prior_churn)


def _offset(newer: FrozenHU5Filing, older: FrozenHU5Filing) -> int:
    """Signed distance from the 365-day target. Positive means a later period."""
    if (
        newer.cik != older.cik
        or older.form_type != "10-Q"
        or newer.is_amendment
        or older.is_amendment
        or older.period_end_date >= newer.period_end_date
        or older.available_at > newer.available_at
    ):
        raise ValueError(f"Invalid 10-Q pair for {newer.accession_number}")
    return 365 - (newer.period_end_date - older.period_end_date).days


def audit_quarterly_pairs(
    filings: Sequence[FrozenHU5Filing],
    changes: Mapping[int, tuple[int, RiskChangeMetrics]],
    *,
    tolerance_days: int,
) -> list[QuarterlyChain]:
    """Follow recorded pairs only. A single pair has no acceleration score."""
    if tolerance_days < 0:
        raise ValueError("Day tolerance must be nonnegative")
    by_id = {row.document_id: row for row in filings}
    if len(by_id) != len(filings):
        raise ValueError("Duplicate frozen filing ID")

    chains = []
    for current_id, (prior_id, metrics) in changes.items():
        current = by_id.get(current_id)
        prior = by_id.get(prior_id)
        if current is None or prior is None:
            raise ValueError(f"Missing filing in pair {current_id}, {prior_id}")
        if current.form_type != "10-Q" or prior_id not in changes:
            continue
        earlier_id, previous = changes[prior_id]
        earlier = by_id.get(earlier_id)
        if earlier is None:
            raise ValueError(f"Missing filing {earlier_id}")
        offset = _offset(current, prior)
        prior_offset = _offset(prior, earlier)
        if metrics.previous_passages != previous.current_passages:
            raise ValueError(f"Inconsistent passage counts for {prior.accession_number}")
        chains.append(
            QuarterlyChain(
                current=current,
                prior=prior,
                earlier=earlier,
                current_offset_days=offset,
                prior_offset_days=prior_offset,
                current_outside=abs(offset) > tolerance_days,
                prior_outside=abs(prior_offset) > tolerance_days,
                current_churn=metrics.churn_rate,
                prior_churn=previous.churn_rate,
                empty_comparison=any(
                    change.current_passages == change.previous_passages == 0
                    for change in (metrics, previous)
                ),
            )
        )
    return chains
