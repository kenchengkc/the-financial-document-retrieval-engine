from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class FilingCoverage(BaseModel):
    document_count: int
    searchable_filing_count: int = Field(description="Filings with passages available in search")
    historical_filing_count: int = Field(description="Filings kept only in the research archive")
    last_successful_update_at: datetime | None = Field(
        description="Completion time of the latest successful ingestion run"
    )


class CoverageResponse(FilingCoverage):
    catalog_count: int = Field(description="NASDAQ/NYSE companies in the ingestion catalog")
    sp500_catalog_count: int = Field(description="S&P 500 names present in the catalog")
    indexed_count: int = Field(description="Companies with embedded chunks searchable via RAG")
    sp500_indexed_count: int = Field(description="S&P 500 companies currently indexed")
    chunk_count: int
    indexed_tickers: list[str]


class CompanySummary(BaseModel):
    ticker: str
    cik: str
    name: str
    exchange: str | None
    document_count: int
    chunk_count: int
    indexed: bool


class CompaniesResponse(BaseModel):
    total: int
    companies: list[CompanySummary]
