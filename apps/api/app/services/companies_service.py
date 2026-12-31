from __future__ import annotations

import threading
import time
from datetime import UTC

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.app.models import Chunk, Company, Document, Embedding, IngestionRun
from apps.api.app.schemas.companies import (
    CompaniesResponse,
    CompanySummary,
    CoverageResponse,
    FilingCoverage,
)
from apps.api.app.services.metric_snapshot_service import (
    read_metric_snapshot,
    write_metric_snapshot,
)
from fdre.ingestion.ticker_map import catalog_company_count, sp500_primary_tickers
from fdre.retrieval.scope import retrieval_indexable_document_clause

_DEMO_TICKERS = frozenset({"EXMPL"})
# Ingestion refreshes persisted snapshots. Cache them across visits to avoid
# waking the database for repeated coverage and company requests.
_COVERAGE_CACHE_TTL_SECONDS = 900.0
_coverage_cache: dict[int, tuple[float, CoverageResponse]] = {}
_coverage_cache_lock = threading.Lock()
_COMPANIES_CACHE_TTL_SECONDS = 900.0
_companies_cache: dict[int, tuple[float, list[CompanySummary]]] = {}
_companies_cache_lock = threading.Lock()
_COVERAGE_SNAPSHOT_KEY = "research-console:coverage"
_COMPANIES_SNAPSHOT_KEY = "research-console:companies"


def get_coverage(session: Session) -> CoverageResponse:
    bind = session.get_bind()
    cache_key = id(bind)
    now = time.monotonic()
    with _coverage_cache_lock:
        cached = _coverage_cache.get(cache_key)
        if cached is not None and cached[0] > now:
            return cached[1].model_copy(deep=True)

    payload = read_metric_snapshot(session, _COVERAGE_SNAPSHOT_KEY)
    if payload is None:
        response = _build_coverage(session)
        _persist_coverage_snapshot(session, response)
    else:
        # Upgrade old snapshots and rebind changed catalogs without scanning embeddings.
        missing = FilingCoverage.model_fields.keys() - payload.keys()
        if missing:
            payload.update(_filing_coverage(session).model_dump())
        response = CoverageResponse.model_validate(payload)
        stale_catalog = not _coverage_snapshot_is_current(response)
        if stale_catalog:
            response = _rebind_coverage_catalog(response)
        if missing or stale_catalog:
            _persist_coverage_snapshot(session, response)

    with _coverage_cache_lock:
        _coverage_cache[cache_key] = (
            now + _COVERAGE_CACHE_TTL_SECONDS,
            response.model_copy(deep=True),
        )
    return response


def _persist_coverage_snapshot(session: Session, response: CoverageResponse) -> None:
    write_metric_snapshot(
        session,
        metric_key=_COVERAGE_SNAPSHOT_KEY,
        payload=response.model_dump(mode="json"),
    )
    session.commit()


def _rebind_coverage_catalog(response: CoverageResponse) -> CoverageResponse:
    indexed_tickers = sorted(
        {
            ticker.upper()
            for ticker in response.indexed_tickers
            if ticker.upper() not in _DEMO_TICKERS
        }
    )
    sp500_catalog = {ticker.upper() for ticker in sp500_primary_tickers()}
    return response.model_copy(
        update={
            "catalog_count": catalog_company_count(),
            "sp500_catalog_count": len(sp500_catalog),
            "indexed_count": len(indexed_tickers),
            "sp500_indexed_count": sum(
                ticker in sp500_catalog for ticker in indexed_tickers
            ),
            "indexed_tickers": indexed_tickers,
        }
    )


def _coverage_snapshot_is_current(response: CoverageResponse) -> bool:
    """Invalidate persisted metrics when universe inputs or derived counts disagree."""
    sp500_catalog = {ticker.upper() for ticker in sp500_primary_tickers()}
    indexed_tickers = [
        ticker.upper()
        for ticker in response.indexed_tickers
        if ticker.upper() not in _DEMO_TICKERS
    ]
    expected_sp500_indexed_count = sum(
        ticker in sp500_catalog for ticker in indexed_tickers
    )
    return (
        response.catalog_count == catalog_company_count()
        and response.sp500_catalog_count == len(sp500_catalog)
        and response.indexed_count == len(indexed_tickers)
        and response.sp500_indexed_count == expected_sp500_indexed_count
    )


def _filing_coverage(session: Session) -> FilingCoverage:
    indexable = retrieval_indexable_document_clause()
    last_success = (
        select(func.max(IngestionRun.completed_at))
        .where(IngestionRun.status == "completed")
        .scalar_subquery()
    )
    total, searchable, historical, updated_at = session.execute(
        select(
            func.count(),
            func.count().filter(indexable, Document.chunks.any()),
            func.count().filter(~indexable),
            last_success,
        ).select_from(Document)
    ).one()
    if updated_at is not None and updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=UTC)
    return FilingCoverage(
        document_count=total,
        searchable_filing_count=searchable,
        historical_filing_count=historical,
        last_successful_update_at=updated_at,
    )


def _build_coverage(session: Session) -> CoverageResponse:
    indexed_tickers = [
        ticker for ticker in _indexed_company_tickers(session) if ticker not in _DEMO_TICKERS
    ]
    sp500_catalog = set(sp500_primary_tickers())
    sp500_indexed = [ticker for ticker in indexed_tickers if ticker in sp500_catalog]

    chunk_count = session.scalar(
        select(func.count(func.distinct(Embedding.chunk_id))).select_from(Embedding)
    ) or 0

    return CoverageResponse(
        catalog_count=catalog_company_count(),
        sp500_catalog_count=len(sp500_catalog),
        indexed_count=len(indexed_tickers),
        sp500_indexed_count=len(sp500_indexed),
        **_filing_coverage(session).model_dump(),
        chunk_count=chunk_count,
        indexed_tickers=indexed_tickers,
    )


def clear_coverage_cache() -> None:
    with _coverage_cache_lock:
        _coverage_cache.clear()
    with _companies_cache_lock:
        _companies_cache.clear()


def _indexed_company_tickers(session: Session) -> list[str]:
    embedded_chunk_exists = (
        select(1)
        .select_from(Chunk)
        .join(Embedding, Embedding.chunk_id == Chunk.id)
        .where(Chunk.document_id == Document.id)
        .exists()
    )
    indexed_company_ids = (
        select(Document.company_id)
        .where(embedded_chunk_exists)
        .distinct()
        .subquery()
    )
    statement = (
        select(Company.ticker)
        .join(indexed_company_ids, indexed_company_ids.c.company_id == Company.id)
        .where(Company.ticker.is_not(None))
        .order_by(Company.ticker)
    )
    return [ticker for ticker in session.scalars(statement) if ticker is not None]


def list_companies(
    session: Session,
    *,
    indexed_only: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> CompaniesResponse:
    rows = _cached_company_rows(session)
    summaries = [
        CompanySummary(
            ticker=row.ticker,
            cik=row.cik,
            name=row.name,
            exchange=row.exchange,
            document_count=row.document_count,
            chunk_count=row.chunk_count,
            indexed=row.chunk_count > 0,
        )
        for row in rows
        if row.ticker not in _DEMO_TICKERS and (not indexed_only or row.chunk_count > 0)
    ]
    page = summaries[offset : offset + limit]
    return CompaniesResponse(total=len(summaries), companies=page)


def _cached_company_rows(session: Session) -> list[CompanySummary]:
    cache_key = id(session.get_bind())
    now = time.monotonic()
    with _companies_cache_lock:
        cached = _companies_cache.get(cache_key)
        if cached is not None and cached[0] > now:
            return cached[1]
    payload = read_metric_snapshot(session, _COMPANIES_SNAPSHOT_KEY)
    if payload is None:
        rows = _indexed_company_rows(session)
        response = CompaniesResponse(total=len(rows), companies=rows)
        write_metric_snapshot(
            session,
            metric_key=_COMPANIES_SNAPSHOT_KEY,
            payload=response.model_dump(mode="json"),
        )
        session.commit()
    else:
        rows = CompaniesResponse.model_validate(payload).companies
    with _companies_cache_lock:
        _companies_cache[cache_key] = (now + _COMPANIES_CACHE_TTL_SECONDS, rows)
    return rows


def refresh_company_snapshots(
    session: Session,
) -> tuple[CoverageResponse, list[CompanySummary]]:
    coverage = _build_coverage(session)
    rows = _indexed_company_rows(session)
    write_metric_snapshot(
        session,
        metric_key=_COVERAGE_SNAPSHOT_KEY,
        payload=coverage.model_dump(mode="json"),
    )
    write_metric_snapshot(
        session,
        metric_key=_COMPANIES_SNAPSHOT_KEY,
        payload=CompaniesResponse(total=len(rows), companies=rows).model_dump(mode="json"),
    )
    session.commit()
    clear_coverage_cache()
    return coverage, rows


def _indexed_company_rows(session: Session) -> list[CompanySummary]:
    statement = (
        select(
            Company.ticker,
            Company.cik,
            Company.name,
            Company.exchange,
            func.count(func.distinct(Document.id)).label("document_count"),
            func.count(func.distinct(Embedding.chunk_id)).label("chunk_count"),
        )
        .select_from(Company)
        .outerjoin(Document, Document.company_id == Company.id)
        .outerjoin(Chunk, Chunk.document_id == Document.id)
        .outerjoin(Embedding, Embedding.chunk_id == Chunk.id)
        .where(Company.ticker.is_not(None))
        .group_by(Company.id)
        .order_by(Company.ticker)
    )
    rows = session.execute(statement).all()
    return [
        CompanySummary(
            ticker=row.ticker,
            cik=row.cik,
            name=row.name,
            exchange=row.exchange,
            document_count=int(row.document_count or 0),
            chunk_count=int(row.chunk_count or 0),
            indexed=int(row.chunk_count or 0) > 0,
        )
        for row in rows
        if row.ticker is not None
    ]
