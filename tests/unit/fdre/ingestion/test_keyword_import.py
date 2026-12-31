from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session

from apps.api.app.db import Base
from apps.api.app.models import Chunk, Company, Document, DocumentElement, Embedding
from fdre.ingestion.filing_discovery import FilingCandidate
from fdre.ingestion.keyword_import import prepare_keyword_filing, write_keyword_filing
from fdre.ingestion.sec_client import SECClient, build_primary_document_url, company_submissions_url
from fdre.parsing.sec_provenance import parse_provenance_from_metadata, verify_sec_filing_replay
from fdre.retrieval.query import SearchFilters
from fdre.retrieval.scope import apply_filing_filters

FILING = FilingCandidate("BRK-B", "0001067983", "10-Q", date(2026, 8, 3), "0001193125-26-123456")
URL = build_primary_document_url(FILING.cik, FILING.accession_number, "quarter.htm")
HTML = b"""<html xmlns="http://www.w3.org/1999/xhtml"
    xmlns:x="http://www.xbrl.org/2003/instance"
    xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
    xmlns:dei="http://xbrl.sec.gov/dei/2026"><body>
<ix:header><ix:resources><x:context id="current">
<x:entity><x:identifier scheme="http://www.sec.gov/CIK">0001067983</x:identifier></x:entity>
<x:period><x:startDate>2026-01-01</x:startDate><x:endDate>2026-06-30</x:endDate></x:period>
</x:context></ix:resources></ix:header>
<ix:nonNumeric name="dei:EntityCentralIndexKey" contextRef="current">0001067983</ix:nonNumeric>
<ix:nonNumeric name="dei:DocumentType" contextRef="current">10-Q</ix:nonNumeric>
<h2>Item 1A. Risk Factors</h2><p>Material supply disruptions.</p>
<p>Some additional risks.</p><p>Material supply disruptions.</p>
<table><tr><th>Revenue</th><th>Q2</th></tr><tr><td>US</td><td>17</td></tr></table>
</body></html>"""


@pytest.fixture
def submission() -> dict[str, Any]:
    return {
        "cik": "1067983",
        "tickers": ["BRK.A", "BRK.B"],
        "filings": {
            "recent": {
                "accessionNumber": ["0001067983-26-888888", FILING.accession_number],
                "form": ["10-Q", "10-Q"],
                "filingDate": ["2026-10-30", "2026-08-03"],
                "reportDate": ["2026-09-30", "2026-06-30"],
                "acceptanceDateTime": ["2026-10-30T20:00:00Z", "2026-08-03T16:20:30-04:00"],
                "primaryDocument": ["newer.htm", "quarter.htm"],
            }
        },
    }


@pytest.fixture
def client(tmp_path: Path, submission: dict[str, Any]) -> SECClient:
    def handle(request: httpx.Request) -> httpx.Response:
        if str(request.url) == company_submissions_url(FILING.cik):
            return httpx.Response(200, json=submission)
        assert str(request.url) == URL
        return httpx.Response(200, content=HTML)

    return SECClient(
        user_agent="FDRE tests test@example.com",
        cache_dir=tmp_path,
        requests_per_second=1000,
        http_client=httpx.Client(transport=httpx.MockTransport(handle)),
    )


def test_keyword_ingest_preserves_lineage_filters_and_transaction_boundary(
    client: SECClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("fdre.ingestion.keyword_import._CHUNK_BATCH_SIZE", 2)
    prepared = prepare_keyword_filing(FILING, client)
    assert prepared.raw_size_bytes == len(HTML)
    assert prepared.chunk_text_bytes > 0
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        with pytest.raises(ValueError, match="issuer"):
            write_keyword_filing(session, prepared)
        company = Company(cik=FILING.cik, ticker="BRK.B", name="Berkshire")
        session.add(company)
        session.commit()
        assert write_keyword_filing(session, prepared) == ("BRK.B", len(prepared.chunks))
        session.rollback()
        assert session.scalar(select(Document.id)) is None
        assert session.scalar(select(Chunk.id)) is None
        assert session.scalar(select(DocumentElement.id)) is None

        # Another import can reuse the IDs from the rolled-back transaction.
        other = Document(
            company=company,
            source_type="sec",
            form_type="10-K",
            accession_number="0001193125-26-111111",
            elements=[DocumentElement(element_type="text", text="Earlier report")],
        )
        session.add(other)
        session.commit()
        observed: list[str] = []
        event.listen(engine, "before_cursor_execute", lambda *args: observed.append(args[2]))
        assert write_keyword_filing(session, prepared) == ("BRK.B", len(prepared.chunks))
        session.commit()
        assert write_keyword_filing(session, prepared) is None
        inserts = [sql for sql in observed if sql.startswith("INSERT INTO chunks ")]
        assert len(inserts) == (len(prepared.chunks) + 1) // 2
        assert not any("FROM chunks" in sql or "embeddings" in sql for sql in observed)
        document = session.scalars(
            select(Document).where(Document.accession_number == FILING.accession_number)
        ).one()
        assert document.primary_document_url == URL
        assert document.available_at == document.accepted_at == datetime(2026, 8, 3, 20, 20, 30)
        assert document.metadata_json and document.metadata_json["keyword_only"] is True
        provenance = parse_provenance_from_metadata(document.metadata_json)
        assert provenance and provenance.raw_sha256 == document.sha256_hash
        assert provenance.source_url == URL
        assert len(verify_sec_filing_replay(HTML, provenance)) == len(document.elements)
        chunks = session.scalars(select(Chunk)).all()
        assert len(chunks) == len({c.chunk_text for c in chunks}) == len(prepared.chunks)
        assert {"table_markdown", "table_summary", "text"} == {c.chunk_type for c in chunks}
        for chunk in chunks:
            assert chunk.element.document_id == document.id
            meta = chunk.metadata_json
            assert meta and meta["document_id"] == document.id
            assert meta["element_id"] == chunk.element_id
            assert meta["source_url"] == URL
            assert meta["accession_number"] == FILING.accession_number
            assert meta["ticker"] == company.ticker
        assert session.scalar(select(func.count()).select_from(Embedding)) == 0
        for second, present in [(29, False), (30, True)]:
            at = datetime(2026, 8, 3, 20, 20, second, tzinfo=UTC)
            filters = SearchFilters(as_of=at, ciks=[FILING.cik], sections=["Risk Factors"])
            statement = apply_filing_filters(select(Chunk, func.random()), filters)
            assert bool(session.scalar(statement)) == present


def test_after_hours_acceptance_precedes_monday_filing(
    submission: dict[str, Any], client: SECClient
) -> None:
    submission["filings"]["recent"]["acceptanceDateTime"][1] = "2026-08-01T00:02:00Z"
    prepared = prepare_keyword_filing(FILING, client)
    assert prepared.document_fields["available_at"] == datetime(2026, 8, 1, 0, 2, tzinfo=UTC)


def test_existing_document_is_untouched(client: SECClient) -> None:
    prepared = prepare_keyword_filing(FILING, client)
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        document = Document(
            company=Company(cik=FILING.cik, ticker="BRK-B", name="Berkshire"),
            source_type="sec",
            form_type=FILING.form_type,
            accession_number=FILING.accession_number,
            metadata_json={"research_archive": {}},
        )
        session.add(document)
        session.commit()
        assert write_keyword_filing(session, prepared) is None
        assert document.metadata_json == {"research_archive": {}}
        assert session.scalar(select(Chunk.id)) is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("cik", "0000001000"),
        ("tickers", ["BRK-A"]),
        ("filings", None),
        ("accessionNumber", "0001067983-26-123457"),
        ("form", "10-Q/A"),
        ("filingDate", "2026-08-04"),
        ("reportDate", "2026-08-04"),
        ("acceptanceDateTime", None),
        ("acceptanceDateTime", "2026-08-03T16:20:30"),
        ("acceptanceDateTime", "2026-05-01T16:20:30Z"),
        ("acceptanceDateTime", "2026-09-01T16:20:30Z"),
        ("primaryDocument", "../wrong.htm"),
    ],
)
def test_conflicting_identity_or_dates_block_download(
    field: str, value: object, submission: dict[str, Any], client: SECClient
) -> None:
    if field in submission:
        submission[field] = value
    else:
        submission["filings"]["recent"][field][1] = value
    with pytest.raises(ValueError):
        prepare_keyword_filing(FILING, client)


def test_duplicate_accession_blocks_download(submission: dict[str, Any], client: SECClient) -> None:
    submission["filings"]["recent"]["accessionNumber"][0] = FILING.accession_number
    with pytest.raises(ValueError, match="ambiguous"):
        prepare_keyword_filing(FILING, client)


@pytest.mark.parametrize(
    "page",
    [
        pytest.param(b"<html><body><p>SEC request blocked.</p></body></html>", id="blocked"),
        pytest.param(HTML.replace(b"0001067983", b"0001045810"), id="other-issuer"),
        pytest.param(HTML.replace(b"0001067983</ix", b"0001045810</ix"), id="wrong-cik-fact"),
        pytest.param(HTML.replace(b"10-Q", b"10-K"), id="wrong-form"),
        pytest.param(HTML.replace(b"2026-06-30", b"2026-03-31"), id="wrong-period"),
        pytest.param(HTML.replace(b"xbrl.sec.gov", b"example.com"), id="fake-taxonomy"),
        pytest.param(HTML.replace(b"</x:entity>", b"<x:segment/></x:entity>"), id="segment"),
        pytest.param(HTML.replace(b"<p>", b'<p id="current">', 1), id="ambiguous-context"),
        pytest.param(HTML.replace(b"</html>", b""), id="truncated"),
    ],
)
def test_unverified_primary_page_is_rejected(
    page: bytes, client: SECClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(__name__ + ".HTML", page)
    with pytest.raises(ValueError, match="cover"):
        prepare_keyword_filing(FILING, client)
