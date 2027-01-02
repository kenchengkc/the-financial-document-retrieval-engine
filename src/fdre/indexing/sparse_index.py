from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from apps.api.app.models import Chunk, Document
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
SearchScope = Literal["all", "standard", "keyword"]
_QUESTION_PREFIX = re.compile(
    r"^(?:which|what) (?:companies|issuers|firms|filings) "
    r"(?:discuss|mention|report|disclose|describe)\s+",
    re.IGNORECASE,
)
_KEYWORD_DOCUMENT = Document.metadata_json["keyword_only"].as_boolean().is_(True)
# A later manual run can embed some or all of the passages in an imported filing.
_KEYWORD_ONLY = _KEYWORD_DOCUMENT & ~Chunk.embeddings.any()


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
        scope: SearchScope = "all",
    ) -> list[SparseHit]:
        if scope == "keyword" and not filters.tickers:
            query = _QUESTION_PREFIX.sub("", query.strip())
        if session.get_bind().dialect.name == "postgresql":
            return self._search_postgres(session, query, filters=filters, limit=limit, scope=scope)
        return self._search_in_memory(session, query, filters=filters, limit=limit, scope=scope)

    def _search_postgres(
        self,
        session: Session,
        query: str,
        *,
        filters: SearchFilters,
        limit: int,
        scope: SearchScope,
    ) -> list[SparseHit]:
        tsquery = build_sparse_tsquery(
            query,
            max_tokens=None if filters.tickers else MAX_SPARSE_TOKENS,
            match_all=scope == "keyword" and not filters.tickers,
        )
        if not tsquery:
            return []
        parsed_query = func.to_tsquery("english", tsquery)
        rank: ColumnElement[float] = func.ts_rank_cd(Chunk.search_vector, parsed_query)
        if scope != "standard" and filters.tickers and " | " in tsquery:
            # Favor a phrase in new reports over repeated mentions of a single
            # word. Keep partial matches for long, conversational questions.
            phrase = func.phraseto_tsquery("english", query)
            # Normalization 32 bounds cover density below 1, even for repetitive tables.
            density = func.ts_rank_cd(Chunk.search_vector, parsed_query, 32)
            bonus = case((Chunk.search_vector.op("@@")(phrase), 1.0), else_=0.0)
            rank = density + bonus if scope == "keyword" else case(
                (_KEYWORD_ONLY, density + bonus), else_=rank
            )
        score = rank.label("sparse_score")
        statement = select(Chunk, score).where(Chunk.search_vector.op("@@")(parsed_query))
        statement = apply_filing_filters(statement, filters)
        if scope == "keyword":
            # Skip a corpus-wide passage search before the first keyword import.
            if not filters.tickers and session.scalar(
                select(Document.id).where(_KEYWORD_DOCUMENT).limit(1)
            ) is None:
                return []
            statement = statement.where(_KEYWORD_ONLY)
        elif scope == "standard":
            statement = statement.where(~_KEYWORD_ONLY)
        rows = session.execute(statement.order_by(score.desc(), Chunk.id).limit(limit)).all()
        return [SparseHit(chunk=chunk, score=float(row_score)) for chunk, row_score in rows]

    def _search_in_memory(
        self,
        session: Session,
        query: str,
        *,
        filters: SearchFilters,
        limit: int,
        scope: SearchScope,
    ) -> list[SparseHit]:
        statement = select(Chunk).order_by(Chunk.id)
        if scope == "keyword":
            statement = apply_filing_filters(statement, filters).where(_KEYWORD_ONLY)
            tokens = sparse_query_terms(query)
            query_tokens = set(tokens if filters.tickers else tokens[:MAX_SPARSE_TOKENS])
        else:
            if scope == "standard":
                statement = statement.join(Document).where(~_KEYWORD_ONLY)
            query_tokens = set(TOKEN_PATTERN.findall(query.casefold()))
        if not query_tokens:
            return []
        hits: list[SparseHit] = []
        for chunk in session.scalars(statement):
            if scope != "keyword" and not chunk_matches_filters(chunk, filters):
                continue
            text_tokens = TOKEN_PATTERN.findall(chunk.chunk_text.casefold())
            frequencies = {token: text_tokens.count(token) for token in query_tokens}
            if not any(frequencies.values()) or (
                scope == "keyword" and not filters.tickers and not all(frequencies.values())
            ):
                continue
            score = sum(math.log1p(count) for count in frequencies.values()) / len(query_tokens)
            hits.append(SparseHit(chunk=chunk, score=score))
        return sorted(hits, key=lambda hit: (-hit.score, hit.chunk.id))[:limit]


def sparse_query_terms(query: str) -> list[str]:
    return [
        token
        for token in dict.fromkeys(TOKEN_PATTERN.findall(query.casefold()))
        if token not in SPARSE_STOPWORDS and len(token) > 1
    ]


def build_sparse_tsquery(
    query: str, *, max_tokens: int | None = None, match_all: bool = False
) -> str:
    """Require all terms for broad keyword matches, allow partial matches within an issuer."""
    return (" & " if match_all else " | ").join(sparse_query_terms(query)[:max_tokens])
