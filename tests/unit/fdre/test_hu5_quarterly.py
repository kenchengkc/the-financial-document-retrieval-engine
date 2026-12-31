import json
import sys
from dataclasses import replace
from datetime import timedelta

import pytest
from scripts.research.hu5_quarterly_audit import main

from fdre.research.hu5_filing_snapshot import (
    FrozenHU5Filing,
    load_hu5_filing_snapshot,
    load_hu5_risk_changes,
)
from fdre.research.hu5_quarterly import audit_quarterly_pairs
from fdre.research.panel import RiskChangeMetrics


def test_both_comparisons_matter_in_the_frozen_snapshot() -> None:
    filings, changes = load_hu5_filing_snapshot(), load_hu5_risk_changes()
    chains = audit_quarterly_pairs(filings, changes, tolerance_days=7)
    assert len(chains) == 690
    assert not any(row.current_outside for row in chains)
    flagged = [row for row in chains if row.prior_outside]
    assert len(flagged) == 301
    assert len({row.current.cik for row in flagged}) == 151
    assert sum(row.score != 0 for row in flagged) == 228
    assert sum(row.empty_comparison for row in flagged) == 69
    assert min(row.prior_offset_days for row in flagged) == 78
    assert max(row.prior_offset_days for row in flagged) == 281

    aep = next(row for row in flagged if row.current.accession_number == "0000004904-26-000059")
    assert aep.prior.accession_number == "0000004904-25-000141"
    assert aep.earlier.accession_number == "0000004904-24-000100"
    assert (aep.current_offset_days, aep.prior_offset_days) == (0, 92)
    assert aep.score == pytest.approx(7 / 23 - 37 / 39)


def _chain() -> tuple[list[FrozenHU5Filing], dict[int, tuple[int, RiskChangeMetrics]]]:
    filings = {row.document_id: row for row in load_hu5_filing_snapshot()}
    changes = load_hu5_risk_changes()
    return [filings[i] for i in (3007, 1100, 1103)], {i: changes[i] for i in (3007, 1100)}


def test_tolerance_is_inclusive_on_both_sides_and_never_changes_scores() -> None:
    filings, changes = _chain()
    current = filings[0]
    delta = timedelta(days=92)
    filings[0] = replace(
        current,
        period_end_date=current.period_end_date + delta,
        accepted_at=current.accepted_at + delta,
        available_at=current.available_at + delta,
    )
    (narrow,) = audit_quarterly_pairs(filings, changes, tolerance_days=91)
    (wide,) = audit_quarterly_pairs(filings[::-1], changes, tolerance_days=92)
    assert (narrow.current_offset_days, narrow.prior_offset_days) == (-92, 92)
    assert narrow.current_outside and narrow.prior_outside
    assert not wide.current_outside and not wide.prior_outside
    assert narrow.score == wide.score
    del changes[1100]
    assert audit_quarterly_pairs(filings, changes, tolerance_days=7) == []


def test_rejects_ambiguous_or_future_sources() -> None:
    filings, changes = _chain()
    current, prior, earlier = filings
    with pytest.raises(ValueError, match="tolerance"):
        audit_quarterly_pairs(filings, changes, tolerance_days=-1)
    with pytest.raises(ValueError, match="Duplicate"):
        audit_quarterly_pairs([*filings, current], changes, tolerance_days=7)
    with pytest.raises(ValueError, match="Missing"):
        audit_quarterly_pairs([current, prior], changes, tolerance_days=7)
    bad_counts = changes | {1100: (1103, RiskChangeMetrics(0, 0, 1, 1))}
    with pytest.raises(ValueError, match="Inconsistent"):
        audit_quarterly_pairs(filings, bad_counts, tolerance_days=7)
    for invalid in (
        replace(earlier, cik="another"),
        replace(earlier, form_type="10-K"),
        replace(earlier, period_end_date=prior.period_end_date),
        replace(earlier, available_at=prior.available_at + timedelta(seconds=1)),
    ):
        with pytest.raises(ValueError, match="Invalid"):
            audit_quarterly_pairs([current, prior, invalid], changes, tolerance_days=7)


def test_command_reports_the_sensitivity_without_changing_raw_scores(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["audit", "--tolerance-days", "78", "--details"])
    main()
    report = json.loads(capsys.readouterr().out)
    assert report["within_both"] == 390
    assert report["outside_either"] == 300
    assert len(report["chains"]) == 690
    for row in report["chains"]:
        assert row["score"] == row["prior_churn"] - row["current_churn"]
