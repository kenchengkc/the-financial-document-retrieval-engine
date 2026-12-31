from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypeVar

from sqlalchemy import or_
from sqlalchemy.sql import ColumnElement, Select

from apps.api.app.models import Chunk, Company, Document, DocumentElement

if TYPE_CHECKING:
    from fdre.retrieval.query import SearchFilters

RESEARCH_ARCHIVE_PROFILE = "fdre-research-archive-v1"
_Row = TypeVar("_Row", bound=tuple[Any, ...])


def document_is_retrieval_indexable(document: Any) -> bool:
    """Return False for documents materialized only for the bounded research archive."""

    metadata = getattr(document, "metadata_json", None) or {}
    archive_metadata = metadata.get("research_archive")
    return not (
        isinstance(archive_metadata, dict)
        and archive_metadata.get("profile") == RESEARCH_ARCHIVE_PROFILE
    )


def retrieval_indexable_document_clause() -> ColumnElement[bool]:
    """SQL predicate excluding research-archive-only documents from live retrieval."""

    archive_profile = Document.metadata_json["research_archive"]["profile"].as_string()
    return or_(
        Document.metadata_json.is_(None),
        archive_profile.is_(None),
        archive_profile != RESEARCH_ARCHIVE_PROFILE,
    )


def apply_filing_filters(
    statement: Select[_Row],
    filters: SearchFilters,
) -> Select[_Row]:
    """Join candidate passages to their filings and limit which ones can be returned."""
    statement = (
        statement.join(Document, Document.id == Chunk.document_id)
        .join(Company, Company.id == Document.company_id)
        .where(retrieval_indexable_document_clause())
    )
    if filters.tickers:
        statement = statement.where(Company.ticker.in_(filters.tickers))
    if filters.ciks:
        statement = statement.where(Company.cik.in_(filters.ciks))
    if filters.accession_numbers:
        statement = statement.where(
            Document.accession_number.in_(filters.accession_numbers)
        )
    if filters.form_types:
        statement = statement.where(Document.form_type.in_(filters.form_types))
    if filters.filing_date_from:
        statement = statement.where(Document.filing_date >= filters.filing_date_from)
    if filters.filing_date_to:
        statement = statement.where(Document.filing_date <= filters.filing_date_to)
    if filters.accepted_at_from:
        statement = statement.where(Document.accepted_at >= filters.accepted_at_from)
    if filters.accepted_at_to:
        statement = statement.where(Document.accepted_at <= filters.accepted_at_to)
    if filters.as_of:
        statement = statement.where(Document.available_at <= filters.as_of)
    if filters.amendment_policy == "exclude":
        statement = statement.where(Document.is_amendment.is_(False))
    elif filters.amendment_policy == "only":
        statement = statement.where(Document.is_amendment.is_(True))
    if filters.sections:
        statement = statement.where(Chunk.section.in_(filters.sections))
    if filters.element_types:
        statement = statement.join(DocumentElement, DocumentElement.id == Chunk.element_id).where(
            DocumentElement.element_type.in_(filters.element_types)
        )
    if filters.chunk_types:
        statement = statement.where(Chunk.chunk_type.in_(filters.chunk_types))
    return statement
