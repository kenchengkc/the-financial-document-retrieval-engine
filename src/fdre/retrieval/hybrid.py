from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence
from time import perf_counter
from typing import Literal

from sqlalchemy.orm import Session

from fdre.indexing.sparse_index import sparse_query_terms
from fdre.retrieval.dense import DenseRetriever
from fdre.retrieval.query import RetrievalCandidate, SearchFilters
from fdre.retrieval.sparse import SparseRetriever

DEFAULT_RRF_K = 60

FusionMethod = Literal["rrf", "weighted"]


def reciprocal_rank_fusion(
    rankings: Sequence[tuple[float, Sequence[int]]],
    *,
    k: int = DEFAULT_RRF_K,
) -> dict[int, float]:
    """Reciprocal Rank Fusion over several ranked id lists.

    Each ranking is ``(weight, [id_by_descending_relevance])`` and contributes
    ``weight / (k + rank)`` to every id it ranks. RRF is rank-based, so it fuses
    lists with incomparable score scales (dense cosine vs BM25 vs lexical) and
    multiple query rewrites without per-list score normalization.
    """
    scores: dict[int, float] = defaultdict(float)
    for weight, ordered_ids in rankings:
        for rank, identifier in enumerate(ordered_ids, start=1):
            scores[identifier] += weight / (k + rank)
    return dict(scores)


class HybridRetriever:
    def __init__(
        self,
        dense: DenseRetriever,
        sparse: SparseRetriever,
        *,
        dense_weight: float = 1.0,
        sparse_weight: float = 1.0,
        # Weighted fusion wins on the labeled benchmark (data/evals): with strong
        # dense embeddings + only two base rankers, preserving the dense score
        # beats RRF's rank-only flattening. RRF stays available for cases with
        # many heterogeneous rankers.
        fusion: FusionMethod = "weighted",
        rrf_k: int = DEFAULT_RRF_K,
        deduplicate_headings: bool = False,
    ) -> None:
        if dense_weight < 0 or sparse_weight < 0 or dense_weight + sparse_weight == 0:
            raise ValueError("retrieval weights must be non-negative and not both zero")
        self.dense = dense
        self.sparse = sparse
        self.fusion = fusion
        self.rrf_k = rrf_k
        self.deduplicate_headings = deduplicate_headings
        if fusion == "weighted":
            total = dense_weight + sparse_weight
            self.dense_weight = dense_weight / total
            self.sparse_weight = sparse_weight / total
        else:
            self.dense_weight = dense_weight
            self.sparse_weight = sparse_weight

    def search(
        self,
        session: Session,
        query: str,
        *,
        filters: SearchFilters,
        limit: int,
        queries: Sequence[str] | None = None,
        timings_ms: dict[str, int] | None = None,
    ) -> list[RetrievalCandidate]:
        # De-duplicate the primary query with any expansion variants; each variant
        # contributes its own dense and sparse ranking to the fusion.
        variants = list(dict.fromkeys([query, *(queries or [])]))
        # Unfiltered thematic scans only need a small diversified pool; a 5x
        # oversample on 2.7M chunks is wasted work before issuer diversification.
        unfiltered = not filters.tickers
        collapse_headings = self.deduplicate_headings and len(filters.tickers) == 1
        candidate_limit = max(limit * 5, 20) if not unfiltered else max(limit, 20)
        store: dict[int, RetrievalCandidate] = {}
        rankings: list[tuple[float, list[int]]] = []

        embedding_started = perf_counter()
        query_vectors = self.dense.provider.embed_texts(list(variants), input_type="query")
        embedding_ms = round((perf_counter() - embedding_started) * 1000)

        dense_ms = 0
        sparse_ms = 0
        for variant, query_vector in zip(variants, query_vectors, strict=True):
            dense_started = perf_counter()
            dense_candidates = self.dense.search_with_vector(
                session,
                query_vector,
                filters=filters,
                limit=candidate_limit,
            )
            dense_ms += round((perf_counter() - dense_started) * 1000)

            sparse_candidates: list[RetrievalCandidate] = []
            if not unfiltered:
                sparse_started = perf_counter()
                sparse_candidates = self.sparse.search(
                    session,
                    variant,
                    filters=filters,
                    limit=candidate_limit,
                    scope="standard",
                )
                sparse_ms += round((perf_counter() - sparse_started) * 1000)
            for candidate in (*dense_candidates, *sparse_candidates):
                _merge_into_store(store, candidate)
            rankings.append((self.dense_weight, [c.chunk_id for c in dense_candidates]))
            if sparse_candidates:
                rankings.append((self.sparse_weight, [c.chunk_id for c in sparse_candidates]))

        keyword_hits: list[RetrievalCandidate] = []
        if self.sparse_weight:
            # Search the original terms once, only among filings without vectors.
            # Keep most slots for dense results, filling any shortfall with keyword hits.
            keyword_limit = max(1, limit // 4, limit - len(store))
            if collapse_headings and not store:
                keyword_limit = candidate_limit
            sparse_started = perf_counter()
            keyword_hits = self.sparse.search(
                session, query, filters=filters, limit=keyword_limit, scope="keyword"
            )
            sparse_ms += round((perf_counter() - sparse_started) * 1000)
            for candidate in keyword_hits:
                _merge_into_store(store, candidate)
            rankings.append((self.sparse_weight, [c.chunk_id for c in keyword_hits]))

        fusion_started = perf_counter()
        if self.fusion == "weighted":
            self._score_weighted(store, {hit.chunk_id for hit in keyword_hits})
        else:
            for chunk_id, score in reciprocal_rank_fusion(rankings, k=self.rrf_k).items():
                store[chunk_id].hybrid_score = score

        ordered = sorted(
            store.values(),
            key=lambda candidate: (-(candidate.hybrid_score or 0.0), candidate.chunk_id),
        )
        # An issuer can repeat the same section heading in every quarter.
        # Keep its best occurrence before truncation, never merge body text.
        ranked: list[RetrievalCandidate] = []
        headings: set[str] = set()
        for candidate in ordered:
            if len(ranked) >= limit:
                break
            if collapse_headings and candidate.metadata.get("element_type") in {
                "title",
                "section_header",
            }:
                heading = " ".join(candidate.text.casefold().split())
                if heading in headings:
                    continue
                headings.add(heading)
            ranked.append(candidate)

        # Dense and lexical scores can crowd every unembedded passage out of
        # a ticker search. Give the reranker one exact match within its budget.
        if (
            self.fusion == "weighted"
            and len(filters.tickers) == 1
            and not collapse_headings
            and keyword_hits
            and 1 < limit < len(ordered)
        ):
            exact = _exact_keyword_ids(query, keyword_hits)
            if exact and not any(hit.chunk_id in exact for hit in ranked):
                ranked[-1] = store[exact[0]]

        for rank, candidate in enumerate(ranked, start=1):
            candidate.rank = rank
        fusion_ms = round((perf_counter() - fusion_started) * 1000)

        if timings_ms is not None:
            timings_ms.update(
                {
                    "embedding": embedding_ms,
                    "dense": dense_ms,
                    "sparse": sparse_ms,
                    "fusion": fusion_ms,
                }
            )
        return ranked

    def _score_weighted(
        self,
        store: dict[int, RetrievalCandidate],
        keyword_ids: set[int],
    ) -> None:
        dense_normalized = _normalized_scores(
            {cid: store[cid].dense_score or 0.0 for cid in store if store[cid].dense_score}
        )
        sparse = {cid: hit.sparse_score for cid, hit in store.items() if hit.sparse_score}
        sparse_normalized = _normalized_scores(sparse)
        if keyword_ids:
            # Compare new matches against all lexical hits, so a lone weak
            # match gets no special boost. Keep the prior scale for older hits.
            standard = {cid: score for cid, score in sparse.items() if cid not in keyword_ids}
            sparse_normalized.update(_normalized_scores(standard))
        for chunk_id, candidate in store.items():
            candidate.hybrid_score = self.dense_weight * dense_normalized.get(
                chunk_id, 0.0
            ) + self.sparse_weight * sparse_normalized.get(chunk_id, 0.0)


def _exact_keyword_ids(query: str, hits: list[RetrievalCandidate]) -> list[int]:
    if len(sparse_query_terms(query)) < 3:
        return []
    phrase = re.escape(" ".join(query.casefold().split()))
    pattern = re.compile(rf"(?<!\w){phrase}(?!\w)")
    # A disclaimer can repeat the search terms more often than the passage
    # about them. Prefer an early mention, breaking ties by keyword rank.
    positions: dict[int, int] = {}
    for hit in hits:
        match = pattern.search(" ".join(hit.text.casefold().split()))
        if match:
            positions[hit.chunk_id] = match.start()
    return sorted(positions, key=positions.__getitem__)


def _merge_into_store(store: dict[int, RetrievalCandidate], candidate: RetrievalCandidate) -> None:
    existing = store.get(candidate.chunk_id)
    if existing is None:
        store[candidate.chunk_id] = candidate.model_copy(deep=True)
        return
    if candidate.dense_score is not None:
        existing.dense_score = (
            candidate.dense_score
            if existing.dense_score is None
            else max(existing.dense_score, candidate.dense_score)
        )
    if candidate.sparse_score is not None:
        existing.sparse_score = (
            candidate.sparse_score
            if existing.sparse_score is None
            else max(existing.sparse_score, candidate.sparse_score)
        )


def _normalized_scores(scores: dict[int, float]) -> dict[int, float]:
    if not scores:
        return {}
    minimum = min(scores.values())
    maximum = max(scores.values())
    if maximum == minimum:
        return dict.fromkeys(scores, 1.0)
    return {chunk_id: (score - minimum) / (maximum - minimum) for chunk_id, score in scores.items()}
