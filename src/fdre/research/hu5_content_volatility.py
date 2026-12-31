"""Daily risk measurements for the fixed Item 1A disclosure cohort."""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import date
from statistics import mean

from fdre.research.hu5_quarterly_returns import RankPair
from fdre.research.signals.study import realized_volatility


@dataclass(frozen=True)
class VolatilityPair(RankPair):
    """More new words and stronger evidence of harm predict higher volatility."""

    volatility: float
    prior_volatility: float
    churn: float

    @property
    def outcome(self) -> float:
        return self.volatility


def _basket_volatility(
    days: list[date], symbols: tuple[str, ...], prices: dict[str, dict[date, float]]
) -> float:
    # Hold equal initial dollar amounts. Averaging daily class returns would
    # rebalance every day and change the holding used in the return study.
    paths = []
    for symbol in symbols:
        quotes = prices.get(symbol, {})
        try:
            paths.append([quotes[day] for day in days])
        except KeyError as exc:
            raise ValueError(f"Missing {symbol} adjusted close on {exc.args[0]}") from exc
    if len(paths) == 1:
        return realized_volatility(paths[0])
    values = [mean(path[i] / path[0] for path in paths) for i in range(len(days))]
    return realized_volatility(values)


def _measure_windows(
    sessions: list[date],
    publication: date,
    start: date,
    end: date,
    symbols: tuple[str, ...],
    prices: dict[str, dict[date, float]],
) -> tuple[float, float]:
    before = bisect_left(sessions, publication)
    if before < 11:
        raise ValueError("Incomplete pre-filing history")
    past = sessions[before - 11 : before]
    future = sessions[bisect_left(sessions, start) : bisect_right(sessions, end)]
    if len(future) != 63 or future[0] != start or future[-1] != end or start <= publication:
        raise ValueError("Expected 63 closes strictly after publication")
    return _basket_volatility(future, symbols, prices), _basket_volatility(past, symbols, prices)
