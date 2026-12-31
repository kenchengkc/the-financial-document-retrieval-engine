"""Check both 10-Q comparisons behind each frozen HU-5 raw score."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from fdre.research.experiments.event_study import FilingEvent
from fdre.research.filing_diffs import QUARTERLY_TOLERANCE_DAYS, quarterly_offset_days
from fdre.research.hu5_filing_snapshot import (
    FrozenHU5Filing,
    load_hu5_filing_snapshot,
    load_hu5_quarterly_history,
    load_hu5_risk_changes,
)
from fdre.research.hu5_frozen_cohort import (
    RESEARCH_WINDOW_END,
    RESEARCH_WINDOW_START,
    FrozenHU5Panel,
)
from fdre.research.panel import FEATURE_VERSION, LEGACY_PANEL_VERSION, RiskChangeMetrics
from fdre.research.signals.risk_churn_acceleration import build_risk_churn_acceleration_events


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
        or newer.company_id != older.company_id
        or newer.accession_number == older.accession_number
        or newer.form_type != "10-Q"
        or older.form_type != "10-Q"
        or newer.is_amendment
        or older.is_amendment
        or older.period_end_date >= newer.period_end_date
        or older.available_at > newer.available_at
        or older.accepted_at > older.available_at
        or newer.accepted_at > newer.available_at
    ):
        raise ValueError(f"Invalid 10-Q pair for {newer.accession_number}")
    return quarterly_offset_days(newer.period_end_date, older.period_end_date)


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


@dataclass(frozen=True, slots=True)
class RiskChurnReplay:
    panel_version: str
    snapshot_id: str
    events: list[FilingEvent]
    quarterly: list[QuarterlyChain]


def replay_hu5_risk_scores(*, baseline: bool = False) -> RiskChurnReplay:
    """Score the original filing universe before membership and sector adjustments."""
    filings = load_hu5_filing_snapshot()
    changes = load_hu5_risk_changes()
    if not baseline:
        history = load_hu5_quarterly_history()
        original = audit_quarterly_pairs(filings, changes, tolerance_days=QUARTERLY_TOLERANCE_DAYS)
        missing = {row.prior.document_id for row in original if row.prior_outside}
        if missing != history.keys():
            raise ValueError("Quarterly history does not match the missing year-ago comparisons")
        filings += tuple(source for source, _ in history.values())
        for prior_id, (source, metrics) in history.items():
            if metrics.current_passages != changes[prior_id][1].current_passages:
                raise ValueError(f"Inconsistent passage counts for filing {prior_id}")
            changes[prior_id] = (source.document_id, metrics)

    cohort = FrozenHU5Panel.from_filings(
        filings,
        start=RESEARCH_WINDOW_START,
        end=RESEARCH_WINDOW_END,
        panel_version=LEGACY_PANEL_VERSION if baseline else FEATURE_VERSION,
    )
    # History supplies evidence only. It must never add an event to the study.
    rows = [doc for doc in cohort.documents if doc.id in changes]
    if len(rows) != len(changes):
        raise ValueError("Incomplete HU-5 filing cohort")
    panel = cohort.materialize(rows, counts=changes, elements={})
    events = build_risk_churn_acceleration_events(panel.rows)
    quarterly = {row.accession_number for row in panel.rows if row.form_type == "10-Q"}
    scored = {e.accession_number: e for e in events if e.accession_number in quarterly}
    chains = audit_quarterly_pairs(filings, changes, tolerance_days=QUARTERLY_TOLERANCE_DAYS)
    if scored.keys() != {c.current.accession_number for c in chains}:
        raise ValueError("Quarterly score coverage changed")
    for chain in chains:
        event = scored[chain.current.accession_number]
        sources = [chain.current, chain.prior, chain.earlier]
        if (
            event.feature_value != chain.score
            or event.feature_lineage is None
            or event.feature_lineage.source_available_at
            != {f.accession_number: f.available_at for f in sources}
            or (not baseline and (chain.current_outside or chain.prior_outside))
        ):
            raise ValueError(f"Invalid quarterly score for {event.accession_number}")
    return RiskChurnReplay(panel.feature_version, panel.corpus_snapshot_id, events, chains)
