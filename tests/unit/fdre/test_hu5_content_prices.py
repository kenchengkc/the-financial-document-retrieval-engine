import hashlib
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from fdre.research import hu5_content_prices as prices


def _row(day: str, adjusted: float, raw: float) -> dict:
    return {"date": day, "adjClose": adjusted, "close": raw, "divCash": 0, "splitFactor": 1}


@pytest.fixture
def quotes() -> dict[str, list[dict]]:
    holidays = {"04-03", "05-25", "06-19", "07-03", "09-07", "11-26"}
    days = (date(2026, 4, 1) + timedelta(days=i) for i in range(248))
    return {
        "SPY": [_row(str(d), 1, 1) for d in days if d.weekday() < 5 and str(d)[5:] not in holidays],
        "AVB": [_row("2026-08-03", 80, 160), _row("2026-08-17", 100, 200)],
        "VMRK": [
            _row("2026-08-18", 64, 80),
            _row("2026-10-29", 72, 72),
            _row("2026-08-17", 12, 12),
            _row("2026-08-19", 68, 85),
            _row("2026-10-30", 66, 66),
        ],
    }


def _stage(cache: Path, quotes: dict[str, list[dict]], patch: pytest.MonkeyPatch) -> None:
    digest = hashlib.sha256()
    for ticker, rows in sorted(quotes.items()):
        path = cache / f"tiingo_{ticker}_20260401_20261204.json"
        path.write_text(json.dumps(rows))
        digest.update(path.name.encode() + b"\0" + path.read_bytes())
    patch.setattr(prices, "PRICE_SHA256", digest.hexdigest())


def test_merger_extends_avb_daily_only_from_conversion_through_exit(
    tmp_path: Path, quotes: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stage(tmp_path, quotes, monkeypatch)
    bars = prices.load_content_prices(tmp_path)
    avb = {str(b.date): b.adjusted_close for b in bars if b.ticker == "AVB"}
    assert avb == {
        "2026-08-03": 80,
        "2026-08-17": 100,
        "2026-08-18": pytest.approx(111.72),
        "2026-08-19": pytest.approx(118.7025),
        "2026-10-29": pytest.approx(125.685),
    }
    quotes["AVB"].append(_row("2026-08-18", 100, 200))
    _stage(tmp_path, quotes, monkeypatch)
    with pytest.raises(ValueError, match="after conversion"):
        prices.load_content_prices(tmp_path)
    (tmp_path / "tiingo_extra.json").write_text("[]")
    with pytest.raises(ValueError, match="digest"):
        prices.load_content_prices(tmp_path)


@pytest.mark.parametrize(
    ("symbol", "index", "change"),
    [
        ("SPY", 0, None),
        ("AVB", 0, None),
        ("AVB", 1, None),
        ("VMRK", 0, None),
        ("VMRK", 1, None),
        ("AVB", 1, {"divCash": 1}),
        ("VMRK", 0, {"splitFactor": 2}),
        ("VMRK", 0, {"close": float("inf")}),
        ("AVB", 1, {"close": 0}),
        ("AVB", 1, {"close": 1e-308}),
        ("VMRK", 1, {"adjClose": float("nan")}),
        ("VMRK", 0, {"close": None}),
    ],
)
def test_refuse_invalid_calendar_or_conversion(
    tmp_path: Path,
    quotes: dict,
    monkeypatch: pytest.MonkeyPatch,
    symbol: str,
    index: int,
    change: dict | None,
) -> None:
    if change is None:
        quotes[symbol].pop(index)
    else:
        quotes[symbol][index].update(change)
    _stage(tmp_path, quotes, monkeypatch)
    with pytest.raises(ValueError):
        prices.load_content_prices(tmp_path)
