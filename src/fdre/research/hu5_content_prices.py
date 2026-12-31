"""Frozen adjusted closes for the quarterly risk content comparison."""

import hashlib
import json
import math
from datetime import date
from pathlib import Path

from fdre.research.experiments.event_study import MarketBar
from fdre.research.market_data import _parse_tiingo

PRICE_SHA256 = "e3bca23bc2ac855438fc75204a152bb8b831bcc669dc982bb10c1d04c1949d9c"
_CALENDAR = "c7841e889dac1aa7754648d58e4431d998c27e7b8460f4a966ea53f9a94c3383"


def _avb_continuation(quotes: dict[tuple[str, str], dict]) -> list[MarketBar]:
    """Bridge the two independently adjusted histories at the share exchange."""
    if any(day > "2026-08-17" for ticker, day in quotes if ticker == "AVB"):
        raise ValueError("Unexpected AVB price after conversion")
    if ("AVB", "2026-08-03") not in quotes:
        raise ValueError("Missing AVB entry price")
    if ("VMRK", "2026-10-29") not in quotes:
        raise ValueError("Missing AVB merger exit price")
    try:
        old = quotes["AVB", "2026-08-17"]
        new = quotes["VMRK", "2026-08-18"]
    except KeyError as exc:
        raise ValueError("Missing AVB merger window price") from exc
    for row in (old, new):
        raw = row.get("close")
        if not isinstance(raw, int | float) or not math.isfinite(raw) or raw <= 0:
            raise ValueError("Invalid merger close")
        if row.get("splitFactor") != 1 or row.get("divCash") != 0:
            raise ValueError("Unexpected split or dividend at conversion")

    # AVB 8-K, accession 0001104659-26-097833, 2.793 successor shares per AVB share.
    factor = old["adjClose"] / old["close"] * 2.793 * new["close"] / new["adjClose"]
    return [
        MarketBar(
            ticker="AVB", date=date.fromisoformat(day), adjusted_close=factor * row["adjClose"]
        )
        for (ticker, day), row in quotes.items()
        if ticker == "VMRK" and "2026-08-18" <= day <= "2026-10-29"
    ]


def load_content_prices(cache: Path) -> list[MarketBar]:
    files = {f.name: f.read_bytes() for f in sorted(cache.glob("tiingo_*.json"))}
    digest = hashlib.sha256()
    for name, data in files.items():
        digest.update(name.encode() + b"\0" + data)
    if digest.hexdigest() != PRICE_SHA256:
        raise ValueError("Frozen price digest mismatch")

    bars: list[MarketBar] = []
    merger = {}
    for name, data in files.items():
        ticker = name.split("_")[1]
        rows = json.loads(data)
        prices = _parse_tiingo(ticker, rows)
        if len(prices) != len(rows):
            raise ValueError(f"Invalid adjusted close for {ticker}")
        if ticker in {"AVB", "VMRK"}:
            for bar, row in zip(prices, rows, strict=True):
                merger[ticker, bar.date.isoformat()] = row
        bars.extend(prices)
    bars.extend(_avb_continuation(merger))
    if any(not math.isfinite(b.adjusted_close) for b in bars):
        raise ValueError("Nonfinite adjusted close")
    if len({(b.ticker, b.date) for b in bars}) != len(bars):
        raise ValueError("Duplicate daily price")
    sessions = sorted(b.date.isoformat() for b in bars if b.ticker == "SPY")
    if hashlib.sha256("\n".join(sessions).encode()).hexdigest() != _CALENDAR:
        raise ValueError("SPY calendar changed")
    return bars
