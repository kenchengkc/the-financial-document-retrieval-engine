from __future__ import annotations

from datetime import date
from pathlib import Path

import httpx
import pytest
import respx

from fdre.ingestion import filing_discovery
from fdre.ingestion.filing_discovery import FilingCandidate, discover_filings
from fdre.ingestion.sec_client import SECClient

_Q4 = "https://www.sec.gov/Archives/edgar/full-index/2025/QTR4/master.idx"
_Q1 = "https://www.sec.gov/Archives/edgar/full-index/2026/QTR1/master.idx"
_HEADER = (
    b"Description: Master Index of EDGAR Dissemination Feed\r\n"
    b"CIK|Company Name|Form Type|Date Filed|Filename\r\n"
    b"---------------------------\r\n"
)
_APPLE = b"320193|Apple Inc.|10-K|2025-12-31|edgar/data/320193/0000320193-25-000079.txt\n"
_DAY = date(2025, 12, 31)


@respx.mock
def test_discovery_spans_quarters_deduplicates_and_matches_by_cik(tmp_path: Path) -> None:
    rows = (
        b"789019|Other name|10-Q|2025-12-31|edgar/data/789019/0001193125-25-000003.txt\n"
        + _APPLE * 2
        + _APPLE.replace(b"2025-12-31", b"2025-12-30")
        + _APPLE.replace(b"10-K", b"10-K/A")
        + _APPLE.replace(b"320193", b"999999")
    )
    respx.get(_Q4).respond(200, content=_HEADER + rows)
    respx.get(_Q1).respond(
        200,
        content=_HEADER
        + b"320193|Apple|10-Q|2026-01-02|edgar/data/320193/0000320193-26-000001.txt\n"
        + b"320193|Apple|10-Q|2026-01-05|edgar/data/320193/0000320193-26-000002.txt\n",
    )
    with SECClient(user_agent="FDRE tests test@example.com", cache_dir=tmp_path) as client:
        results = discover_filings(client, filed_from=_DAY, filed_to=date(2026, 1, 2))

    assert results == (
        FilingCandidate("AAPL", "0000320193", "10-K", _DAY, "0000320193-25-000079"),
        FilingCandidate("MSFT", "0000789019", "10-Q", _DAY, "0001193125-25-000003"),
        FilingCandidate("AAPL", "0000320193", "10-Q", date(2026, 1, 2), "0000320193-26-000001"),
    )


@respx.mock
def test_discovery_rechecks_the_changing_index_and_propagates_errors(tmp_path: Path) -> None:
    route = respx.get(_Q4).respond(200, content=_HEADER + _APPLE.replace(b"10-K", b"8-K"))
    with SECClient(user_agent="FDRE tests test@example.com", cache_dir=tmp_path) as client:
        assert discover_filings(client, filed_from=_DAY, filed_to=_DAY) == ()
        route.respond(404)
        with pytest.raises(httpx.HTTPStatusError):
            discover_filings(client, filed_from=_DAY, filed_to=_DAY)


@pytest.mark.parametrize(
    "payload",
    [
        b"<html>Request blocked</html>",
        _HEADER,
        _HEADER + _APPLE + b"320193|Apple|10-K\n",
        _HEADER + _APPLE.replace(b"2025-12-31", b"2025-12-32"),
        _HEADER + _APPLE.replace(b"000079.txt", b"bad.txt"),
        _HEADER + _APPLE.replace(b"/320193/", b"/789019/"),
        _HEADER + _APPLE + _APPLE.replace(b"10-K", b"10-Q"),
        _HEADER + _APPLE + _APPLE.replace(b"320193|", b"789019|").replace(b"/320193/", b"/789019/"),
    ],
)
@respx.mock
def test_rejects_invalid_index_or_conflicting_accessions(tmp_path: Path, payload: bytes) -> None:
    respx.get(_Q4).respond(200, content=payload)
    with (
        SECClient(user_agent="FDRE tests test@example.com", cache_dir=tmp_path) as client,
        pytest.raises(ValueError),
    ):
        discover_filings(client, filed_from=_DAY, filed_to=_DAY)


@respx.mock
def test_rejects_invalid_range_and_ambiguous_issuers_before_fetching(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with SECClient(user_agent="FDRE tests test@example.com") as client:
        with pytest.raises(ValueError, match="filed_from"):
            discover_filings(client, filed_from=_DAY, filed_to=date(2025, 12, 30))

        monkeypatch.setattr(filing_discovery, "sp500_primary_tickers", lambda: ("GOOG", "GOOGL"))
        with pytest.raises(ValueError, match="CIK"):
            discover_filings(client, filed_from=_DAY, filed_to=_DAY)
