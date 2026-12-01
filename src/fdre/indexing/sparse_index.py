from __future__ import annotations

import math
import re
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.app.models import Chunk
from fdre.retrieval.query import SearchFilters, chunk_matches_filters
from fdre.retrieval.scope import apply_filing_filters

TOKEN_PATTERN = re.compile(r"[A-Za-z0-9]+")
SPARSE_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "to",
    "which",
    "with",
}
MAX_SPARSE_TOKENS = 8


@dataclass(frozen=True, slots=True)
class SparseHit:
    chunk: Chunk
    score: float


class PostgresFullTextIndexer:
    """Use PostgreSQL full-text ranking with an offline SQLite fallback."""

    def search(
        self,
        session: Session,
        query: str,
        *,
        filters: SearchFilters,
        limit: int,
    ) -> list[SparseHit]:
        if session.get_bind().dialect.name == "postgresql":
            return self._search_postgres(session, query, filters=filters, limit=limit)
        return self._search_in_memory(session, query, filters=filters, limit=limit)

    def _search_postgres(
        self,
        session: Session,
        query: str,
        *,
        filters: SearchFilters,
        limit: int,
    ) -> list[SparseHit]:
        tsquery = build_sparse_tsquery(
            query,
            max_tokens=None if filters.tickers else MAX_SPARSE_TOKENS,
        )
        if not tsquery:
            return []
        parsed_query = func.to_tsquery("english", tsquery)
        score = func.ts_rank_cd(Chunk.search_vector, parsed_query).label("sparse_score")
        statement = select(Chunk, score).where(Chunk.search_vector.op("@@")(parsed_query))
        statement = apply_filing_filters(statement, filters)
        rows = session.execute(
            statement.order_by(score.desc(), Chunk.id).limit(limit)
        ).all()
        return [
            SparseHit(chunk=chunk, score=float(row_score))
            for chunk, row_score in rows
        ]

    def _search_in_memory(
        self,
        session: Session,
        query: str,
        *,
        filters: SearchFilters,
        limit: int,
    ) -> list[SparseHit]:
        query_tokens = set(TOKEN_PATTERN.findall(query.casefold()))
        if not query_tokens:
            return []
        hits: list[SparseHit] = []
        for chunk in session.scalars(select(Chunk).order_by(Chunk.id)):
            if not chunk_matches_filters(chunk, filters):
                continue
            text_tokens = TOKEN_PATTERN.findall(chunk.chunk_text.casefold())
            frequencies = {token: text_tokens.count(token) for token in query_tokens}
            if not any(frequencies.values()):
                continue
            score = sum(math.log1p(count) for count in frequencies.values()) / len(
                query_tokens
            )
            hits.append(SparseHit(chunk=chunk, score=score))
        return sorted(hits, key=lambda hit: (-hit.score, hit.chunk.id))[:limit]


def build_sparse_tsquery(query: str, *, max_tokens: int | None = None) -> str:
    """Build an OR query so partial lexical matches remain retrievable."""

    tokens = [
        token
        for token in dict.fromkeys(TOKEN_PATTERN.findall(query.casefold()))
        if token not in SPARSE_STOPWORDS and len(token) > 1
    ]
    if max_tokens is not None:
        tokens = tokens[:max_tokens]
    return " | ".join(tokens)
