"""Find new annual and quarterly reports for the current S&P 500 catalog."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from io import BytesIO

from fdre.ingestion.sec_client import SECClient, normalize_cik
from fdre.ingestion.ticker_map import (
    LISTED_COMPANIES_PATH,
    SP500_TICKERS_PATH,
    get_company_seed,
    sp500_primary_tickers,
)

_INDEX_ROOT = "https://www.sec.gov/Archives/edgar/full-index"
_HEADER = b"CIK|Company Name|Form Type|Date Filed|Filename"
_FILING_PATH = re.compile(r"edgar/data/([0-9]{1,10})/([0-9]{10}-[0-9]{2}-[0-9]{6})\.txt")


@dataclass(frozen=True, slots=True)
class FilingCandidate:
    ticker: str
    cik: str
    form_type: str
    filing_date: date
    accession_number: str


def _sp500_by_cik() -> dict[str, str]:
    # Discovery must never silently fall back to the five demo tickers.
    if not SP500_TICKERS_PATH.is_file() or not LISTED_COMPANIES_PATH.is_file():
        raise ValueError("Missing S&P 500 or listed company catalog")
    issuers: dict[str, str] = {}
    for ticker in sp500_primary_tickers():
        company = get_company_seed(ticker)
        if company.cik in issuers or company.ticker != ticker:
            raise ValueError(f"Ambiguous S&P 500 ticker for CIK {company.cik}")
        issuers[company.cik] = ticker
    if not issuers:
        raise ValueError("Empty S&P 500 catalog")
    return issuers


def _index_filings(
    content: bytes, issuers: dict[str, str], filed_from: date, filed_to: date
) -> Iterator[FilingCandidate]:
    lines = BytesIO(content)
    if not any(line.strip() == _HEADER for line in lines):
        raise ValueError("Missing SEC master index header")
    has_rows = False
    for row, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line or line.startswith(b"---"):
            continue
        # Read from both ends so punctuation in the company name cannot shift columns.
        cik_text, _, rest = line.decode("latin-1").partition("|")
        fields = rest.rsplit("|", 3)
        if len(fields) != 4 or not all(fields) or not cik_text.isdecimal():
            raise ValueError(f"Malformed SEC master index row {row}")
        _, form, filed, path = fields
        has_rows = True
        if form not in {"10-K", "10-Q"}:
            continue
        cik = normalize_cik(cik_text)
        filing_date = date.fromisoformat(filed)
        if cik not in issuers or not filed_from <= filing_date <= filed_to:
            continue
        match = _FILING_PATH.fullmatch(path)
        # Filing agents may supply the accession prefix. The directory identifies the issuer.
        if not match or normalize_cik(match[1]) != cik:
            raise ValueError(f"Invalid SEC filing path for CIK {cik}")
        yield FilingCandidate(issuers[cik], cik, form, filing_date, match[2])
    if not has_rows:
        raise ValueError("Empty SEC master index")


def _quarter(day: date) -> int:
    return day.year * 4 + (day.month - 1) // 3


def discover_filings(
    client: SECClient, *, filed_from: date, filed_to: date
) -> tuple[FilingCandidate, ...]:
    """Read one SEC master index per quarter intersecting the inclusive filing dates."""
    if filed_from > filed_to:
        raise ValueError("filed_from cannot be later than filed_to")
    issuers = _sp500_by_cik()
    filings: dict[str, FilingCandidate] = {}
    for quarter in range(_quarter(filed_from), _quarter(filed_to) + 1):
        year, offset = divmod(quarter, 4)
        url = f"{_INDEX_ROOT}/{year}/QTR{offset + 1}/master.idx"
        content = client.get_bytes(url, use_cache=False)
        for filing in _index_filings(content, issuers, filed_from, filed_to):
            accession = filing.accession_number
            if accession in filings and filings[accession] != filing:
                raise ValueError(f"Conflicting SEC records for accession {accession}")
            filings[accession] = filing
    return tuple(
        sorted(filings.values(), key=lambda f: (f.filing_date, f.ticker, f.accession_number))
    )
