from datetime import date, timedelta
from math import sqrt

import pytest

from fdre.research.hu5_content_returns import content_report
from fdre.research.hu5_content_volatility import (
    VolatilityPair,
    _basket_volatility,
    _measure_windows,
)
from fdre.research.signals.study import realized_volatility


def test_realized_volatility_uses_simple_returns_without_centering() -> None:
    assert realized_volatility([100, 110, 121]) == pytest.approx(0.10)
    assert realized_volatility([100, 110, 88]) == pytest.approx(sqrt(0.025))
    with pytest.raises(ValueError):
        realized_volatility([100])


def test_equal_initial_weights_are_held_and_every_class_close_is_required() -> None:
    days = [date(2026, 5, i) for i in (4, 5, 6)]
    quotes = {
        "A": dict(zip(days, [10.0, 20.0, 20.0], strict=True)),
        "B": dict(zip(days, [100.0, 100.0, 50.0], strict=True)),
    }
    # Equal dollars at entry give combined values 1, 1.5 and 1.25.
    result = _basket_volatility(days, ("A", "B"), quotes)
    assert result == pytest.approx(sqrt((0.5**2 + (1 / 6) ** 2) / 2))
    del quotes["B"][days[1]]
    with pytest.raises(ValueError, match=r"B.*2026-05-05"):
        _basket_volatility(days, ("A", "B"), quotes)


def test_history_stops_before_publication_even_for_an_after_close_event() -> None:
    days = [date(2026, 4, 1) + timedelta(days=i) for i in range(80)]
    prices = dict.fromkeys(days, 100.0)
    # Filing after close on day 12, event on day 13. The price jumps at the
    # filing and event closes do not belong to either measurement.
    prices[days[12]], prices[days[13]] = 200.0, 300.0
    prices[days[76]] = 120.0
    prices[days[77]] = 400.0
    future, past = _measure_windows(days, days[12], days[14], days[76], ("A",), {"A": prices})
    assert past == 0
    assert future == pytest.approx(0.2 / sqrt(62))
    with pytest.raises(ValueError, match="history"):
        _measure_windows(days, days[10], days[12], days[74], ("A",), {"A": prices})
    with pytest.raises(ValueError, match="63"):
        _measure_windows(days, days[12], days[14], days[75], ("A",), {"A": prices})


def test_content_comparison_with_prior_volatility_and_word_count_controls() -> None:
    rows = [
        VolatilityPair(
            accession=str(i),
            cik=str(i % 16),
            available_at="2026-05-04" if i < 16 else "2026-08-05",
            start="2026-05-05" if i < 16 else "2026-08-06",
            end="2026-08-04" if i < 16 else "2026-11-03",
            original=float(40 - i),
            corrected=float((i * 7) % 32),
            volatility=float((i * 7) % 32),
            prior_volatility=float(i % 3),
            churn=0.5,
        )
        for i in range(32)
    ]
    report = content_report(rows)
    assert report["decision"] == "content"
    assert report["issuers"] == 16 and report["filings"] == 32
    assert report["content"] == pytest.approx(1)
    assert report["partial_rank_correlation"] == pytest.approx(1)
