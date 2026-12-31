from dataclasses import asdict, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from fdre.research.experiments.event_study import FilingEvent, MarketBar
from fdre.research.hu5_multiclass import (
    HU5EventOutcomeMapping,
    HU5MultiClassOutcomeUnavailableError,
    HU5OutcomeComponent,
)
from fdre.research.hu5_quarterly_returns import (
    PairedReturn,
    _compare,
    _decision,
    _issuer_interval,
    _load_mapping,
    _load_prices,
    _resolve_windows,
    paired_scores,
    quarterly_report,
)


def test_frozen_split_includes_ties_and_only_uses_published_filings() -> None:
    pairs = paired_scores()
    assert len(pairs) == 415
    test = [p for p in pairs if p.current.available_at.date() >= date(2025, 7, 1)]
    assert len(test) == 279
    assert len({p.current.cik for p in test}) == 137
    assert sum(p.original.earlier != p.corrected.earlier for p in test) == 134
    assert any(p.original.prior_outside and p.original.score == p.corrected.score for p in test)
    assert all(p.corrected.earlier.available_at <= p.corrected.prior.available_at for p in test)
    assert all(p.current.available_at.date() < date(2026, 4, 1) for p in test)


def test_cache_checks_fail_before_using_unknown_inputs(tmp_path: Path) -> None:
    (tmp_path / "mapping.json").write_text('{"outcome_mappings": []}')
    with pytest.raises(ValueError, match="lineage"):
        _load_mapping(tmp_path)
    with pytest.raises(ValueError, match="calendar"):
        _load_prices(tmp_path)


def test_exact_sessions_and_class_basket_after_close() -> None:
    # Friday at the close in New York. Monday is the event, Tuesday is +1.
    at_close = datetime(2025, 7, 11, 20, tzinfo=UTC)
    event = FilingEvent(
        ticker="A", accession_number="a", available_at=at_close, max_source_available_at=at_close
    )
    days = [date(2025, 7, 11) + timedelta(days=i) for i in range(100)]
    days = [day for day in days if day.weekday() < 5 and day != date(2025, 9, 1)]
    basket = HU5EventOutcomeMapping(
        "a",
        "2025-07-11",
        "snap",
        "001",
        "CIK-001",
        (HU5OutcomeComponent(1, "A", "m", "i"), HU5OutcomeComponent(2, "B", "m", "i")),
    )
    bars = [
        MarketBar(ticker=ticker, date=day, adjusted_close=price if day == days[64] else 100)
        for ticker, price in [("SPY", 105), ("A", 130), ("B", 90)]
        for day in days
    ]
    (window,) = _resolve_windows([event], bars, {"a": basket})
    assert window.event_session == date(2025, 7, 14)
    assert tuple(bar.date for bar in window.benchmark) == (date(2025, 7, 15), days[64])
    assert window.to_return().abnormal_return == pytest.approx(0.05)
    single = replace(basket, components=basket.components[:1], observation_ticker="A")
    (window,) = _resolve_windows([event], bars, {"a": single})
    assert window.to_return().abnormal_return == pytest.approx(0.25)
    for mapping in (basket, single):
        incomplete = [b for b in bars if b.ticker != "A" or b.date != days[64]]
        with pytest.raises(HU5MultiClassOutcomeUnavailableError):
            _resolve_windows([event], incomplete, {"a": mapping})
    with pytest.raises(ValueError, match="leakage"):
        _resolve_windows(
            [event.model_copy(update={"max_source_available_at": at_close + timedelta(seconds=1)})],
            bars,
            {"a": basket},
        )


def test_rank_change_with_ties_and_paired_issuer_bootstrap() -> None:
    rows = [
        PairedReturn(
            accession=str(i),
            cik=str(i // 2),
            available_at="2025-07-15T14:00:00-04:00",
            prior="p",
            original_source="o",
            corrected_source="c",
            start="2025-07-16",
            end="2025-10-13",
            original=-float(i // 2),
            corrected=float(i // 2),
            excess_return=float(i),
        )
        for i in range(20)
    ]
    result = _compare(rows)
    assert result.original is not None and result.corrected is not None
    assert result.original == pytest.approx(-0.9962335082737976)
    assert result.corrected == pytest.approx(-result.original)
    assert result.delta == pytest.approx(2 * result.corrected)
    interval = _issuer_interval(rows)
    assert interval == _issuer_interval(list(reversed(rows)))
    assert interval[0] > 1.8
    assert _compare([replace(r, corrected=0.0) for r in rows]).delta is None

    # Earlier outcomes can overlap the first test quarter. They must stay separate.
    earlier = [
        replace(r, available_at="2025-06-30T14:00:00-04:00", excess_return=-r.excess_return)
        for r in rows
    ]
    report = quarterly_report(rows + earlier)
    assert report["test"] == asdict(result)
    assert report["earlier_context"] == asdict(_compare(earlier))
    assert report["decision"] == "inconclusive"


def test_improvement_requires_interval_and_time_stability() -> None:
    assert _decision((0.01, 0.1), [0.01, 0.04, 0.1]) == "improved"
    assert _decision((-0.1, -0.01), [-0.01, -0.04, -0.1]) == "deteriorated"
    assert _decision((-0.01, 0.1), [0.01, 0.04, 0.1]) == "inconclusive"
    assert _decision((0.01, 0.1), [0.01, -0.04, 0.1]) == "inconclusive"
    assert _decision((0.01, 0.1), [0.01, None, 0.1]) == "inconclusive"
