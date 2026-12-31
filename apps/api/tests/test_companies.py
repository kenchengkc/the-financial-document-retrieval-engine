from __future__ import annotations

import json
from collections.abc import Generator
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from apps.api.app.db import Base, get_db_session
from apps.api.app.main import create_app
from apps.api.app.models import (
    Chunk,
    Company,
    Document,
    DocumentElement,
    IngestionRun,
    ResearchMetricSnapshot,
)
from apps.api.app.services.companies_service import (
    clear_coverage_cache,
    get_coverage,
    list_companies,
    record_keyword_additions,
    refresh_company_snapshots,
)
from fdre.indexing.embeddings import LocalHashEmbeddingProvider, rebuild_embeddings
from fdre.ingestion.ticker_map import _load_listed_companies, _sp500_primary_tickers
from fdre.retrieval.scope import RESEARCH_ARCHIVE_PROFILE


@pytest.fixture(autouse=True)
def clear_catalog_cache() -> Generator[None, None, None]:
    _load_listed_companies.cache_clear()
    _sp500_primary_tickers.cache_clear()
    clear_coverage_cache()
    yield
    _load_listed_companies.cache_clear()
    _sp500_primary_tickers.cache_clear()
    clear_coverage_cache()


def _seed_indexed_company(session: Session, *, ticker: str, cik: str, name: str) -> None:
    company = Company(ticker=ticker, cik=cik, name=name, exchange="Nasdaq")
    document = Document(
        company=company,
        source_type="sec",
        form_type="10-K",
        accession_number=f"{cik}-25-000001",
    )
    element = DocumentElement(
        document=document,
        element_type="text",
        section="Business",
        text=f"{name} revenue grew year over year.",
        reading_order=1,
    )
    document.chunks.append(
        Chunk(
            element=element,
            chunk_text=element.text or "",
            chunk_type="text",
            section="Business",
            token_count=6,
        )
    )
    session.add(company)
    session.commit()
    rebuild_embeddings(session, LocalHashEmbeddingProvider(dimensions=8))


def test_coverage_reports_catalog_and_indexed_counts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listed_path = tmp_path / "listed_companies.json"
    listed_path.write_text(
        json.dumps(
            {
                "company_count": 2,
                "companies": [
                    {
                        "cik": "0000320193",
                        "name": "Apple Inc.",
                        "exchange": "Nasdaq",
                        "primary_ticker": "AAPL",
                        "tickers": ["AAPL"],
                    },
                    {
                        "cik": "0001652044",
                        "name": "Alphabet Inc.",
                        "exchange": "Nasdaq",
                        "primary_ticker": "GOOG",
                        "tickers": ["GOOG", "GOOGL"],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    sp500_path = tmp_path / "sp500_tickers.json"
    sp500_path.write_text(
        json.dumps({"primary_tickers": ["AAPL", "GOOG"]}),
        encoding="utf-8",
    )
    monkeypatch.setattr("fdre.ingestion.ticker_map.LISTED_COMPANIES_PATH", listed_path)
    monkeypatch.setattr("fdre.ingestion.ticker_map.SP500_TICKERS_PATH", sp500_path)

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        _seed_indexed_company(
            session,
            ticker="AAPL",
            cik="0000320193",
            name="Apple Inc.",
        )
        company = Company(
            ticker="GOOG",
            cik="0001652044",
            name="Alphabet Inc.",
            exchange="Nasdaq",
        )
        document = Document(
            company=company,
            source_type="sec",
            form_type="10-K",
            accession_number="0001652044-25-000001",
        )
        element = DocumentElement(
            document=document,
            element_type="text",
            section="Business",
            text="Alphabet revenue grew year over year.",
            reading_order=1,
        )
        document.chunks.append(
            Chunk(
                element=element,
                chunk_text=element.text or "",
                chunk_type="text",
                section="Business",
                token_count=6,
            )
        )
        session.add(company)
        session.commit()

    def override_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db_session] = override_session
    client = TestClient(app)

    response = client.get("/coverage")

    assert response.status_code == 200
    payload = response.json()
    assert payload["catalog_count"] == 2
    assert payload["sp500_catalog_count"] == 2
    assert payload["indexed_count"] == 1
    assert payload["sp500_indexed_count"] == 1
    assert payload["indexed_tickers"] == ["AAPL"]
    assert payload["document_count"] == 2
    assert payload["searchable_filing_count"] == 2
    assert payload["historical_filing_count"] == 0
    assert payload["last_successful_update_at"] is None
    assert payload["last_embedding_update_at"] is None
    assert payload["latest_filing_date"] is None
    assert payload["chunk_count"] == 1


def test_coverage_counts_each_searchable_filing_once_and_only_archived_history() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        company = Company(ticker="AAPL", cik="0000320193", name="Apple Inc.")
        for accession, passages in (
            ("live", 2),
            ("pending", 0),
            ("archive", 0),
            ("archive-with-passages", 1),
        ):
            document = Document(
                company=company,
                source_type="sec",
                form_type="10-K",
                accession_number=accession,
                filing_date=date(2026, 11, 1 if accession == "live" else 2),
            )
            if accession.startswith("archive"):
                document.metadata_json = {"research_archive": {"profile": RESEARCH_ARCHIVE_PROFILE}}
            for _ in range(passages):
                document.chunks.append(
                    Chunk(
                        element=DocumentElement(document=document, element_type="text"),
                        chunk_text="Revenue grew.",
                        chunk_type="text",
                    )
                )
        session.add(company)
        session.commit()

        coverage = get_coverage(session)

    assert coverage.document_count == 4
    assert coverage.searchable_filing_count == 1
    assert coverage.historical_filing_count == 2
    assert coverage.latest_filing_date == date(2026, 11, 1)


def test_coverage_reports_only_the_latest_successful_ingestion() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        for day, status in ((1, "completed"), (2, "completed"), (3, "failed")):
            session.add(
                IngestionRun(
                    run_key=f"run-{day}",
                    pipeline="sec",
                    status=status,
                    config_json={},
                    stage_counts_json={},
                    failures_json=[],
                    provider_usage_json={},
                    completed_at=datetime(2026, 11, day, tzinfo=UTC),
                )
            )
        session.commit()

        coverage = get_coverage(session)

    assert coverage.last_successful_update_at == datetime(2026, 11, 2, tzinfo=UTC)


def test_embedding_date_requires_a_successful_batch_with_new_embeddings() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        for day, pipeline, status, count in (
            (1, "ticker_batch", "completed", 5),
            (2, "ticker_batch", "failed", 2),
            (3, "ticker_batch", "completed", 0),
            (4, "company_facts_batch", "completed", 7),
        ):
            session.add(
                IngestionRun(
                    run_key=f"run-{day}",
                    pipeline=pipeline,
                    status=status,
                    config_json={},
                    stage_counts_json={},
                    failures_json=[],
                    provider_usage_json={"new_embeddings": count},
                    completed_at=datetime(2026, 11, day, tzinfo=UTC),
                )
            )
        session.commit()
        coverage = get_coverage(session)
    assert coverage.last_embedding_update_at == datetime(2026, 11, 1, tzinfo=UTC)
    assert coverage.last_successful_update_at == datetime(2026, 11, 4, tzinfo=UTC)


@pytest.mark.parametrize("legacy", [False, True])
def test_keyword_snapshot_updates_match_cold_counts_before_and_after_embedding(
    legacy: bool,
) -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        _seed_indexed_company(session, ticker="AAPL", cik="0000320193", name="Apple Inc.")
        company = Company(ticker="MSFT", cik="0000789019", name="Microsoft Corporation")
        session.add(company)
        refresh_company_snapshots(session)
        assert get_coverage(session).indexed_tickers == ["AAPL"]
        assert list_companies(session, indexed_only=True).total == 1
        if legacy:
            snapshot = session.get(ResearchMetricSnapshot, "research-console:coverage")
            assert snapshot
            snapshot.payload_json = {
                key: value
                for key, value in snapshot.payload_json.items()
                if key not in {"latest_filing_date", "last_embedding_update_at"}
            }
            session.commit()

        for day in (1, 2):
            filing = Document(
                company=company,
                source_type="sec",
                form_type="10-Q",
                filing_date=date(2026, 11, day),
                accession_number=f"msft-{day}",
                metadata_json={"keyword_only": True},
            )
            for _ in range(day):
                filing.chunks.append(
                    Chunk(
                        element=DocumentElement(document=filing, element_type="text"),
                        chunk_text="Data center expansion.",
                        chunk_type="text",
                    )
                )
            session.add(filing)
        completed_at = datetime(2026, 11, 3, tzinfo=UTC)
        session.add(
            IngestionRun(
                run_key="weekly",
                pipeline="keyword_filings",
                status="completed",
                config_json={},
                stage_counts_json={},
                failures_json=[],
                provider_usage_json={},
                completed_at=completed_at,
            )
        )
        session.flush()
        statements: list[str] = []
        event.listen(engine, "before_cursor_execute", lambda *args: statements.append(args[2]))
        record_keyword_additions(session, {"MSFT": [1, 2]}, completed_at)
        assert session.in_transaction()
        session.commit()
        clear_coverage_cache()
        updated = get_coverage(session)
        companies = list_companies(session, indexed_only=True)
        assert not any("FROM embeddings" in sql or "JOIN embeddings" in sql for sql in statements)
        assert updated.indexed_tickers == ["AAPL", "MSFT"]
        assert updated.document_count == updated.searchable_filing_count == 3
        assert updated.chunk_count == 4
        assert updated.latest_filing_date == date(2026, 11, 2)
        assert updated.last_successful_update_at == completed_at
        assert updated.last_embedding_update_at is None
        assert companies.total == 2
        assert companies.companies[1].document_count == 2
        assert companies.companies[1].chunk_count == 3

        assert refresh_company_snapshots(session) == (updated, companies.companies)
        rebuild_embeddings(session, LocalHashEmbeddingProvider(dimensions=8))
        assert refresh_company_snapshots(session) == (updated, companies.companies)


def test_companies_endpoint_supports_indexed_only_filter() -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        company = Company(ticker="MSFT", cik="0000789019", name="Microsoft Corporation")
        document = Document(
            company=company,
            source_type="sec",
            form_type="10-K",
            accession_number="0000789019-25-000001",
        )
        session.add(company)
        session.add(document)
        session.commit()

    def override_session() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db_session] = override_session
    client = TestClient(app)

    all_response = client.get("/companies")
    indexed_response = client.get("/companies", params={"indexed_only": True})

    assert all_response.status_code == 200
    assert indexed_response.status_code == 200
    assert all_response.json()["total"] == 1
    assert indexed_response.json()["total"] == 0


def test_coverage_reuses_cached_database_counts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listed_path = tmp_path / "listed_companies.json"
    listed_path.write_text(
        json.dumps(
            {
                "company_count": 1,
                "companies": [
                    {
                        "cik": "0000320193",
                        "name": "Apple Inc.",
                        "exchange": "Nasdaq",
                        "primary_ticker": "AAPL",
                        "tickers": ["AAPL"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    sp500_path = tmp_path / "sp500_tickers.json"
    sp500_path.write_text(
        json.dumps({"primary_tickers": ["AAPL"]}),
        encoding="utf-8",
    )
    monkeypatch.setattr("fdre.ingestion.ticker_map.LISTED_COMPANIES_PATH", listed_path)
    monkeypatch.setattr("fdre.ingestion.ticker_map.SP500_TICKERS_PATH", sp500_path)

    engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        _seed_indexed_company(
            session,
            ticker="AAPL",
            cik="0000320193",
            name="Apple Inc.",
        )

        first = get_coverage(session)
        clear_coverage_cache()
        session.execute(delete(Company))
        session.commit()
        second = get_coverage(session)

    assert first == second
