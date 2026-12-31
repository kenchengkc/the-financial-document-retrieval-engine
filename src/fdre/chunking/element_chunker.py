from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from apps.api.app.models import Chunk, Document, DocumentElement
from fdre.retrieval.scope import document_is_retrieval_indexable


class ChunkSpec(BaseModel):
    chunk_text: str
    chunk_type: str
    section: str | None
    page_start: int | None
    page_end: int | None
    token_count: int
    metadata: dict[str, Any] = Field(default_factory=dict)


class ElementChunker:
    """Split document text elements without crossing source-element boundaries."""

    def __init__(self, max_tokens: int = 220) -> None:
        if max_tokens < 1:
            raise ValueError("max_tokens must be positive")
        self.max_tokens = max_tokens

    def chunk(
        self,
        element: DocumentElement,
        *,
        metadata: dict[str, Any],
    ) -> list[ChunkSpec]:
        if element.element_type == "table":
            return []

        text = (element.text or "").strip()
        if not text:
            return []

        chunks: list[ChunkSpec] = []
        for index, token_group in enumerate(_groups(text.split(), self.max_tokens)):
            chunk_text = " ".join(token_group)
            chunks.append(
                ChunkSpec(
                    chunk_text=chunk_text,
                    chunk_type="text",
                    section=element.section,
                    page_start=element.page_number,
                    page_end=element.page_number,
                    token_count=len(token_group),
                    metadata={
                        **metadata,
                        "source_element_type": element.element_type,
                        "element_chunk_index": index,
                    },
                )
            )
        return chunks


def document_chunk_metadata(document: Document, element: DocumentElement) -> dict[str, Any]:
    return {
        "ticker": document.company.ticker,
        "cik": document.company.cik,
        "company_name": document.company.name,
        "form_type": document.form_type,
        "filing_date": document.filing_date.isoformat() if document.filing_date else None,
        "accepted_at": document.accepted_at.isoformat() if document.accepted_at else None,
        "available_at": document.available_at.isoformat() if document.available_at else None,
        "is_amendment": document.is_amendment,
        "amends_accession_number": document.amends_accession_number,
        "accession_number": document.accession_number,
        # Preserve the canonical SEC URL with the passage so clients can always
        # take an answer back to its primary filing. The web client can derive
        # the SEC filing index from CIK + accession for older chunks created
        # before this field existed.
        "source_url": document.primary_document_url or document.source_url,
        "section": element.section,
        "page_number": element.page_number,
        "element_type": element.element_type,
        "document_id": document.id,
        "element_id": element.id,
    }


def chunk_specs(
    elements: Iterable[DocumentElement], *, max_tokens: int = 220
) -> Iterator[tuple[int, ChunkSpec]]:
    """Yield each distinct passage with the index of its first source element."""
    from fdre.chunking.table_chunker import TableChunker

    text_chunker = ElementChunker(max_tokens=max_tokens)
    table_chunker = TableChunker()
    seen: set[str] = set()
    for index, element in enumerate(elements):
        chunker = table_chunker if element.element_type == "table" else text_chunker
        for spec in chunker.chunk(element, metadata={}):
            key = " ".join(spec.chunk_text.split()).casefold()
            if key not in seen:
                seen.add(key)
                yield index, spec


def chunk_fields(document: Document, element: DocumentElement, spec: ChunkSpec) -> dict[str, Any]:
    return {
        "chunk_text": spec.chunk_text,
        "chunk_type": spec.chunk_type,
        "section": spec.section,
        "page_start": spec.page_start,
        "page_end": spec.page_end,
        "token_count": spec.token_count,
        "metadata_json": document_chunk_metadata(document, element) | spec.metadata,
    }


def rebuild_document_chunks(
    session: Session,
    document_id: int,
    *,
    max_tokens: int = 220,
) -> list[Chunk]:
    document = session.scalar(select(Document).where(Document.id == document_id).with_for_update())
    if document is None:
        raise ValueError(f"Document {document_id} does not exist")
    # Load company in a separate query; joinedload + FOR UPDATE breaks on Postgres.
    _ = document.company
    # Research-archive-only documents intentionally retain parsed sections without
    # entering the live lexical/vector corpus. Fail closed before deleting or
    # rebuilding any existing chunks so force-rechunk cannot mutate archive rows.
    if not document_is_retrieval_indexable(document):
        return []

    session.execute(delete(Chunk).where(Chunk.document_id == document_id))
    session.flush()

    stored: list[Chunk] = []
    elements = sorted(
        session.scalars(
            select(DocumentElement).where(DocumentElement.document_id == document_id)
        ).all(),
        key=lambda element: (
            element.reading_order is None,
            element.reading_order or 0,
            element.id,
        ),
    )
    for index, spec in chunk_specs(elements, max_tokens=max_tokens):
        element = elements[index]
        chunk = Chunk(document=document, element=element, **chunk_fields(document, element, spec))
        session.add(chunk)
        stored.append(chunk)

    session.commit()
    return stored


def _groups(tokens: list[str], size: int) -> Iterable[list[str]]:
    for start in range(0, len(tokens), size):
        yield tokens[start : start + size]
