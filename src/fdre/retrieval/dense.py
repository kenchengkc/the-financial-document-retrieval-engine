from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol, SupportsFloat, SupportsIndex, runtime_checkable

from pgvector.sqlalchemy import HALFVEC
from sqlalchemy import cast, func, select, text
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from apps.api.app.models import Chunk, Embedding
from fdre.indexing.embeddings import EmbeddingProvider, cosine_similarity
from fdre.retrieval.query import RetrievalCandidate, SearchFilters, chunk_matches_filters
from fdre.retrieval.scope import apply_filing_filters

# Higher ef_search improves ANN recall on large issuer corpora (e.g. JPM).
# Unfiltered scans need a broader ANN search to retain exact-search recall across
# the full corpus; candidate hydration stays bounded separately below.
FILTERED_HNSW_EF_SEARCH = 400
UNFILTERED_HNSW_EF_SEARCH = 1000

VectorScalar = str | SupportsFloat | SupportsIndex


@runtime_checkable
class SupportsToList(Protocol):
    def to_list(self) -> Iterable[VectorScalar]: ...


@runtime_checkable
class SupportsToListNumpy(Protocol):
    def tolist(self) -> Iterable[VectorScalar]: ...


class DenseRetriever:
    def __init__(self, provider: EmbeddingProvider) -> None:
        self.provider = provider

    def search(
        self,
        session: Session,
        query: str,
        *,
        filters: SearchFilters,
        limit: int,
    ) -> list[RetrievalCandidate]:
        query_vector = self.provider.embed_texts([query], input_type="query")[0]
        return self.search_with_vector(
            session, query_vector, filters=filters, limit=limit
        )

    def search_with_vector(
        self,
        session: Session,
        query_vector: list[float],
        *,
        filters: SearchFilters,
        limit: int,
    ) -> list[RetrievalCandidate]:
        if session.bind is not None and session.bind.dialect.name == "postgresql":
            return self._search_postgres(
                session,
                query_vector,
                filters=filters,
                limit=limit,
            )

        rows = session.execute(
            select(Chunk, Embedding)
            .join(Embedding, Embedding.chunk_id == Chunk.id)
            .where(
                Embedding.provider == self.provider.name,
                Embedding.model == self.provider.model,
            )
        ).all()
        candidates = [
            RetrievalCandidate(
                chunk_id=chunk.id,
                text=chunk.chunk_text,
                metadata=chunk.metadata_json or {},
                dense_score=cosine_similarity(
                    query_vector, _as_float_list(embedding.vector)
                ),
            )
            for chunk, embedding in rows
            if chunk_matches_filters(chunk, filters)
        ]
        return sorted(
            candidates,
            key=lambda candidate: (-(candidate.dense_score or 0.0), candidate.chunk_id),
        )[:limit]

    def _search_postgres(
        self,
        session: Session,
        query_vector: list[float],
        *,
        filters: SearchFilters,
        limit: int,
    ) -> list[RetrievalCandidate]:
        use_halfvec = (
            self.provider.name == "voyage"
            and self.provider.model == "voyage-4-large"
            and self.provider.dimensions == 512
        )
        if use_halfvec:
            base_distance = cast(Embedding.vector, HALFVEC(512)).cosine_distance(
                query_vector
            )
        else:
            base_distance = Embedding.vector.cosine_distance(query_vector)

        exact_filtered_window = bool(
            filters.accession_numbers
            or (
                filters.tickers
                and filters.accepted_at_from is not None
                and filters.accepted_at_to is not None
            )
        )
        distance: ColumnElement[float] = (
            func.abs(base_distance).label("distance")
            if exact_filtered_window
            else base_distance.label("distance")
        )

        if not exact_filtered_window:
            ef_search = (
                FILTERED_HNSW_EF_SEARCH
                if filters.tickers
                else UNFILTERED_HNSW_EF_SEARCH
            )
            session.execute(text(f"SET LOCAL hnsw.ef_search = {ef_search}"))

        model_filters = (
            Embedding.provider == self.provider.name,
            Embedding.model == self.provider.model,
            Embedding.dimensions == self.provider.dimensions,
        )
        statement = (
            select(Chunk, distance)
            .join(Embedding, Embedding.chunk_id == Chunk.id)
            .where(*model_filters)
        )
        if use_halfvec and not filters.tickers:
            # HNSW can serve the distance-only order. Break ties by chunk ID after
            # the shortlist has been joined to the filings and filtered.
            neighbor_ids = session.scalars(
                select(Embedding.chunk_id)
                .where(*model_filters)
                .order_by(distance)
                .limit(max(limit * 3, limit))
            ).all()
            if not neighbor_ids:
                return []
            statement = statement.where(Chunk.id.in_(neighbor_ids))

        statement = apply_filing_filters(statement, filters)
        rows = session.execute(statement.order_by(distance, Chunk.id).limit(limit)).all()
        return [
            RetrievalCandidate(
                chunk_id=chunk.id,
                text=chunk.chunk_text,
                metadata=chunk.metadata_json or {},
                dense_score=max(-1.0, min(1.0, 1.0 - float(row_distance))),
            )
            for chunk, row_distance in rows
        ]


def _as_float_list(vector: object) -> list[float]:
    if isinstance(vector, SupportsToList):
        return [float(value) for value in vector.to_list()]
    if isinstance(vector, SupportsToListNumpy):
        return [float(value) for value in vector.tolist()]
    if isinstance(vector, (list, tuple)):
        return [float(value) for value in vector]
    text = str(vector).strip()
    if "HalfVector(" in text:
        start = text.find("[")
        end = text.rfind("]")
        if start >= 0 and end > start:
            text = text[start + 1 : end]
    elif text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    return [float(part) for part in text.split(",") if part.strip()]
