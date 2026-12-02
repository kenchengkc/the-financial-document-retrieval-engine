"""Filing metadata for replaying the September 2026 HU-5 study."""

import csv
import gzip
import hashlib
from dataclasses import dataclass
from datetime import date, datetime
from functools import cache
from importlib.resources import files

from fdre.research.panel import RiskChangeMetrics

_SNAPSHOT = "hu5_filings_20260907.csv.gz"
_CSV_SHA256 = "cb31480e8d6b7185624fc0f8f6bb43b6263793bb550cb653ba0a8ffed0844a44"
_RISK_CHANGES = "hu5_risk_changes_20260907.csv.gz"
HU5_RISK_CHANGES_SHA256 = "ecb30d44565932506bcad167b1f927cb04e6bf140833d8b22bba5864472960c5"


@dataclass(frozen=True, slots=True)
class FrozenHU5Filing:
    document_id: int
    company_id: int
    ticker: str | None
    cik: str
    accession_number: str
    form_type: str
    period_end_date: date
    accepted_at: datetime
    available_at: datetime
    is_amendment: bool
    sha256_hash: str
    sector: str = "Unknown"


def _verified_csv(filename: str, expected_sha256: str) -> list[str]:
    raw_csv = gzip.decompress(files("fdre.research").joinpath(filename).read_bytes())
    if hashlib.sha256(raw_csv).hexdigest() != expected_sha256:
        raise ValueError(f"Frozen HU-5 input {filename} does not match its recorded SHA-256.")
    return raw_csv.decode("utf-8").splitlines()


@cache
def load_hu5_filing_snapshot() -> tuple[FrozenHU5Filing, ...]:
    """Load the verified metadata for the study's issuers, including prior filings."""
    return tuple(
        FrozenHU5Filing(
            document_id=int(row["document_id"]),
            company_id=int(row["company_id"]),
            ticker=row["ticker"] or None,
            cik=row["cik"],
            accession_number=row["accession_number"],
            form_type=row["form_type"],
            period_end_date=date.fromisoformat(row["period_end_date"]),
            accepted_at=datetime.fromisoformat(row["accepted_at"]),
            available_at=datetime.fromisoformat(row["available_at"]),
            is_amendment=bool(int(row["is_amendment"])),
            sha256_hash=row["sha256_hash"],
            sector=row["sector"],
        )
        for row in csv.DictReader(_verified_csv(_SNAPSHOT, _CSV_SHA256))
    )


def load_hu5_risk_changes() -> dict[int, tuple[int, RiskChangeMetrics]]:
    """Return each original filing's comparable prior and four passage counts."""
    rows = csv.reader(_verified_csv(_RISK_CHANGES, HU5_RISK_CHANGES_SHA256))
    if next(rows, None) != [
        "document_id",
        "prior_document_id",
        "added",
        "removed",
        "current_passages",
        "previous_passages",
    ]:
        raise ValueError("Invalid frozen HU-5 risk change columns.")
    counts = {}
    for row in rows:
        document, prior, added, removed, current, previous = map(int, row)
        if (
            document in counts
            or not (0 <= added <= current and 0 <= removed <= previous)
            or current - added != previous - removed
        ):
            raise ValueError(f"Invalid frozen HU-5 risk change counts for filing {document}.")
        counts[document] = (prior, RiskChangeMetrics(added, removed, current, previous))
    return counts
