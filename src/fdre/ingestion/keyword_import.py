"""Prepare a single SEC filing before opening a database transaction."""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from apps.api.app.models import Chunk, Company, Document, DocumentElement
from fdre.chunking.element_chunker import ChunkSpec, chunk_fields, chunk_specs
from fdre.ingestion.filing_discovery import FilingCandidate
from fdre.ingestion.sec_client import (
    SECClient,
    build_primary_document_url,
    company_submissions_url,
    extract_filings,
)
from fdre.parsing.ratio_cells import matches_filing_cover
from fdre.parsing.sec_provenance import metadata_with_parse_provenance, parse_sec_filing_bytes
from fdre.research.filing_ratios import index_ratio_cells

_CHUNK_BATCH_SIZE = 500


@dataclass(frozen=True, slots=True)
class PreparedKeywordFiling:
    candidate: FilingCandidate
    document_fields: dict[str, Any]
    elements: tuple[dict[str, Any], ...]
    chunks: tuple[tuple[int, ChunkSpec], ...]
    raw_size_bytes: int

    @property
    def chunk_text_bytes(self) -> int:
        return sum(len(spec.chunk_text.encode()) for _, spec in self.chunks)


def _ticker(symbol: str) -> str:
    return symbol.strip().upper().replace(".", "-")


def _submission(candidate: FilingCandidate, client: SECClient) -> dict[str, Any]:
    if (
        candidate.form_type not in {"10-K", "10-Q"}
        or not re.fullmatch(r"[0-9]{10}", candidate.cik)
        or not re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", candidate.accession_number)
    ):
        raise ValueError("Invalid filing candidate")
    data = client.get_json(company_submissions_url(candidate.cik), use_cache=False)
    cik, tickers = str(data.get("cik")), data.get("tickers")
    if (
        not cik.isdecimal()
        or cik.zfill(10) != candidate.cik
        or not isinstance(tickers, list)
        or _ticker(candidate.ticker) not in {_ticker(t) for t in tickers if isinstance(t, str)}
    ):
        raise ValueError(f"SEC issuer mismatch for {candidate.ticker}")
    filings = data.get("filings")
    recent = filings.get("recent") if isinstance(filings, dict) else None
    accessions = recent.get("accessionNumber") if isinstance(recent, dict) else None
    if not isinstance(accessions, list) or accessions.count(candidate.accession_number) != 1:
        raise ValueError(f"Missing or ambiguous SEC accession {candidate.accession_number}")
    rows = extract_filings(
        [data],
        [candidate.form_type],
        filed_from=candidate.filing_date,
        filed_to=candidate.filing_date,
    )
    for row in rows:
        if row["accession_number"] == candidate.accession_number:
            return row
    raise ValueError(f"SEC filing date or form mismatch for {candidate.accession_number}")


def prepare_keyword_filing(candidate: FilingCandidate, client: SECClient) -> PreparedKeywordFiling:
    filing = _submission(candidate, client)
    filename = filing["primary_document"]
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.html?", filename, re.I):
        raise ValueError("Expected an SEC primary HTML document")
    accepted = datetime.fromisoformat(str(filing["acceptance_datetime"]))
    period = date.fromisoformat(str(filing["report_date"]))
    if accepted.utcoffset() is None:
        raise ValueError("SEC acceptance time must include a UTC offset")
    # After-hours submissions can be filed on the following business day.
    accepted_day = accepted.astimezone(ZoneInfo("America/New_York")).date()
    if not period <= accepted_day <= candidate.filing_date:
        raise ValueError("Inconsistent SEC report, acceptance or filing dates")
    url = build_primary_document_url(candidate.cik, candidate.accession_number, filename)
    raw = client.get_bytes(url)
    if not matches_filing_cover(raw, cik=candidate.cik, form_type=candidate.form_type, end=period):
        raise ValueError(f"Unverified SEC filing cover for {candidate.accession_number}")
    parsed, provenance = parse_sec_filing_bytes(raw, source_url=url)
    elements = tuple(
        {
            "element_type": item.element_type,
            "page_number": item.page_number,
            "section": item.section,
            "text": item.text,
            "markdown": item.markdown,
            "json_payload": item.metadata,
            "bbox": item.bbox,
            "reading_order": item.reading_order,
        }
        for item in parsed
    )
    chunks = tuple(chunk_specs(DocumentElement(**fields) for fields in elements))
    if not chunks:
        raise ValueError(f"No searchable content for {candidate.accession_number}")
    fields: dict[str, Any] = {
        "source_type": "sec",
        "form_type": candidate.form_type,
        "filing_date": candidate.filing_date,
        "period_end_date": period,
        "accepted_at": accepted.astimezone(UTC),
        "available_at": accepted.astimezone(UTC),
        "is_amendment": False,
        "accession_number": candidate.accession_number,
        "primary_document_url": url,
        "source_url": company_submissions_url(candidate.cik),
        "sha256_hash": provenance.raw_sha256,
        "metadata_json": metadata_with_parse_provenance(
            {"primary_document": filename, "keyword_only": True}, provenance
        ),
    }
    document = Document(company=Company(cik=candidate.cik), **fields)
    if not index_ratio_cells(document, raw):
        raise ValueError(f"Invalid SEC filing lineage for {candidate.accession_number}")
    fields["metadata_json"] = document.metadata_json
    return PreparedKeywordFiling(candidate, fields, elements, chunks, provenance.raw_size_bytes)


def write_keyword_filing(
    session: Session, prepared: PreparedKeywordFiling
) -> tuple[str, int] | None:
    """Insert once in the caller's transaction. An existing accession is never rewritten."""
    candidate = prepared.candidate
    company = session.scalar(select(Company).where(Company.cik == candidate.cik).with_for_update())
    if not company or not company.ticker or _ticker(company.ticker) != _ticker(candidate.ticker):
        raise ValueError(f"Unknown or changed issuer for {candidate.ticker}")
    existing = session.scalar(
        select(Document.company_id).where(Document.accession_number == candidate.accession_number)
    )
    if existing is not None:
        if existing != company.id:
            raise ValueError("Existing accession belongs to another issuer")
        return None

    document = Document(company=company, **prepared.document_fields)
    session.add(document)
    session.flush()
    elements = [DocumentElement(document_id=document.id, **row) for row in prepared.elements]
    session.add_all(elements)
    session.flush()
    # psycopg otherwise sends one INSERT per chunk when there is no RETURNING clause.
    for start in range(0, len(prepared.chunks), _CHUNK_BATCH_SIZE):
        rows = [
            {
                "document_id": document.id,
                "element_id": elements[index].id,
                **chunk_fields(document, elements[index], spec),
            }
            for index, spec in prepared.chunks[start : start + _CHUNK_BATCH_SIZE]
        ]
        session.execute(insert(Chunk).values(rows))
    return company.ticker, len(prepared.chunks)
