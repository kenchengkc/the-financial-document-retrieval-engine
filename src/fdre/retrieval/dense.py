from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol, SupportsFloat, SupportsIndex, runtime_checkable

from pgvector.sqlalchemy import HALFVEC
from sqlalchemy import cast, func, literal, select, text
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
# Keep the default 50-candidate search depth when a dated caller wants a shorter prefix.
MIN_DATED_SHORTLIST = 150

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
        if not exact_filtered_window:
            ef_search = (
                FILTERED_HNSW_EF_SEARCH
                if filters.tickers
                else UNFILTERED_HNSW_EF_SEARCH
            )
            session.execute(text(f"SET LOCAL hnsw.ef_search = {ef_search}"))

        use_shortlist = use_halfvec and not filters.tickers
        distance: ColumnElement[float] = base_distance.label("distance")
        # Generic plans need the fixed model constants to match the partial HNSW index.
        statement = (
            select(Chunk, distance)
            .join(Embedding, Embedding.chunk_id == Chunk.id)
            .where(
                Embedding.provider == literal(self.provider.name, literal_execute=use_shortlist),
                Embedding.model == literal(self.provider.model, literal_execute=use_shortlist),
                Embedding.dimensions
                == literal(self.provider.dimensions, literal_execute=use_shortlist),
            )
        )
        statement = apply_filing_filters(statement, filters)
        order = func.abs(distance) if exact_filtered_window else distance
        if use_shortlist:
            # Rank eligible IDs before fetching passage text. HNSW needs a distance-only
            # order, while exact searches can break ties before the first limit.
            ranked = statement.with_only_columns(Chunk.id, distance)
            if exact_filtered_window:
                ranked = ranked.order_by(order, Chunk.id).limit(limit)
            else:
                depth = 3 * limit
                if filters.as_of is not None:
                    depth = max(depth, MIN_DATED_SHORTLIST)
                ranked = ranked.order_by(distance).limit(literal(depth, literal_execute=True))
            neighbors = ranked.subquery()
            distance = neighbors.c.distance
            statement = select(Chunk, distance).join(neighbors, neighbors.c.id == Chunk.id)
            # Re-sort by the returned cosine distance, even when HNSW sees a near tie.
            order = func.abs(distance)

        rows = session.execute(statement.order_by(order, Chunk.id).limit(limit)).all()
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
