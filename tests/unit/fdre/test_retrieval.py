from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import respx
from alembic import command
from alembic.config import Config
from httpx import Response
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from apps.api.app.config import Settings
from apps.api.app.db import Base
from apps.api.app.models import Chunk, Company, Document, DocumentElement, Embedding
from apps.api.app.services.retrieval_service import search_documents
from fdre.indexing.embeddings import (
    LocalHashEmbeddingProvider,
    VoyageEmbeddingProvider,
    rebuild_embeddings,
)
from fdre.retrieval.dense import DenseRetriever
from fdre.retrieval.hybrid import HybridRetriever, reciprocal_rank_fusion
from fdre.retrieval.preprocess import (
    apply_latest_filing_filter,
    load_company_references,
    preprocess_query,
)
from fdre.retrieval.query import AmendmentPolicy, RetrievalCandidate, SearchFilters
from fdre.retrieval.rerank import FakeReranker, VoyageReranker, reranker_from_settings
from fdre.retrieval.scope import RESEARCH_ARCHIVE_PROFILE
from fdre.retrieval.sparse import SparseRetriever


def _seed_retrieval_data(session: Session) -> None:
    company = Company(ticker="NVDA", cik="0001045810", name="NVIDIA Corporation")
    document = Document(
        company=company,
        source_type="sec",
        form_type="10-K",
        accession_number="0001045810-25-000023",
    )
    for order, (section, text) in enumerate(
        [
            ("Business", "Data center revenue increased with AI demand."),
            ("Risk Factors", "Export controls may restrict product sales."),
            ("Business", "Gaming revenue also increased."),
        ],
        start=1,
    ):
        element = DocumentElement(
            document=document,
            element_type="text",
            section=section,
            text=text,
            reading_order=order,
        )
        document.chunks.append(
            Chunk(
                element=element,
                chunk_text=text,
                chunk_type="text",
                section=section,
                token_count=len(text.split()),
                metadata_json={
                    "ticker": "NVDA",
                    "cik": "0001045810",
                    "form_type": "10-K",
                    "section": section,
                    "element_type": "text",
                },
            )
        )
    session.add(company)
    session.commit()


def test_company_references_exclude_historical_issuers_without_current_tickers() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                Company(ticker="NVDA", cik="0001045810", name="NVIDIA Corporation"),
                Company(ticker=None, cik="0000000001", name="Historical Issuer"),
            ]
        )
        session.commit()

        references = load_company_references(session)

    assert [(row.ticker, row.name) for row in references] == [
        ("NVDA", "NVIDIA Corporation")
    ]


def test_dense_sparse_hybrid_and_reranking() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    provider = LocalHashEmbeddingProvider(dimensions=32)
    with Session(engine) as session:
        _seed_retrieval_data(session)
        rebuild_embeddings(session, provider)
        filters = SearchFilters(tickers=["NVDA"], sections=["Business"])
        dense = DenseRetriever(provider)
        sparse = SparseRetriever()
        dense_results = dense.search(
            session,
            "AI data center revenue",
            filters=filters,
            limit=5,
        )
        sparse_results = sparse.search(
            session,
            "AI data center revenue",
            filters=filters,
            limit=5,
        )
        hybrid_results = HybridRetriever(dense, sparse).search(
            session,
            "AI data center revenue",
            filters=filters,
            limit=5,
        )
        reranked = FakeReranker().rerank(
            "gaming revenue",
            hybrid_results,
            top_n=2,
        )

        assert dense_results
        assert sparse_results
        assert len({result.chunk_id for result in hybrid_results}) == len(hybrid_results)
        assert all(result.metadata["section"] == "Business" for result in hybrid_results)
        assert any(result.dense_score is not None for result in hybrid_results)
        assert any(result.sparse_score is not None for result in hybrid_results)
        assert reranked[0].rerank_score is not None
        assert "Gaming" in reranked[0].text


def test_retrieval_filters_by_exact_accession() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    provider = LocalHashEmbeddingProvider(dimensions=32)
    older_text = "AI data center revenue increased dramatically."
    with Session(engine) as session:
        _seed_retrieval_data(session)
        company = session.scalar(select(Company).where(Company.ticker == "NVDA"))
        assert company is not None
        older_document = Document(
            company=company,
            source_type="sec",
            form_type="10-K",
            accession_number="0001045810-24-000001",
        )
        older_element = DocumentElement(
            document=older_document,
            element_type="text",
            section="Business",
            text=older_text,
            reading_order=1,
        )
        older_chunk = Chunk(
            document=older_document,
            element=older_element,
            chunk_text=older_text,
            chunk_type="text",
            section="Business",
            token_count=len(older_text.split()),
            metadata_json={
                "ticker": "NVDA",
                "cik": "0001045810",
                "form_type": "10-K",
                "section": "Business",
                "element_type": "text",
            },
        )
        session.add(older_document)
        session.commit()
        rebuild_embeddings(session, provider)

        filters = SearchFilters(
            tickers=["NVDA"],
            accession_numbers=["0001045810-25-000023"],
            sections=["Business"],
        )
        dense_results = DenseRetriever(provider).search(
            session,
            "AI data center revenue",
            filters=filters,
            limit=10,
        )
        sparse_results = SparseRetriever().search(
            session,
            "AI data center revenue",
            filters=filters,
            limit=10,
        )

        assert dense_results
        assert sparse_results
        assert older_chunk.id not in {result.chunk_id for result in dense_results}
        assert older_chunk.id not in {result.chunk_id for result in sparse_results}
        for results in (dense_results, sparse_results):
            accessions = set(
                session.scalars(
                    select(Document.accession_number)
                    .join(Chunk, Chunk.document_id == Document.id)
                    .where(
                        Chunk.id.in_([result.chunk_id for result in results])
                    )
                )
            )
            assert accessions == {"0001045810-25-000023"}


def test_broad_search_blends_marked_filings_without_swamping_dense_matches() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    provider = LocalHashEmbeddingProvider(dimensions=32)
    retriever = HybridRetriever(DenseRetriever(provider), SparseRetriever())
    with Session(engine) as session:
        _seed_retrieval_data(session)
        rebuild_embeddings(session, provider)
        original = retriever.search(session, "data center", filters=SearchFilters(), limit=4)
        assert len(original) == 3
        new = Document(
            company=Company(ticker="NEW", cik="0000012345", name="New Company"),
            source_type="sec",
            form_type="10-Q",
            accession_number="new",
            metadata_json={"keyword_only": True},
        )
        for _ in range(8):
            new.chunks.append(
                Chunk(
                    element=DocumentElement(document=new, element_type="text"),
                    chunk_text="Data center construction increased.",
                    chunk_type="text",
                )
            )
        session.add(new)
        session.commit()
        mixed = retriever.search(session, "data center", filters=SearchFilters(), limit=4)
        assert [hit.chunk_id for hit in mixed if hit.dense_score is not None] == [
            hit.chunk_id for hit in original
        ]
        assert sum(hit.sparse_score is not None for hit in mixed) == 1
        assert retriever.search(
            session, "data breach", filters=SearchFilters(accession_numbers=["new"]), limit=4
        ) == []
        only_new = retriever.search(
            session, "data center", filters=SearchFilters(accession_numbers=["new"]), limit=4
        )
        for question in (
            "Which issuers discuss data center?",
            "Which companies mention data center?",
        ):
            hits = retriever.search(session, question, filters=SearchFilters(), limit=4)
            assert any(hit.chunk_id == new.chunks[0].id for hit in hits)
        # Generic terms added for finance queries must not create spurious evidence.
        assert not retriever.search(
            session,
            "operating leases",
            queries=["operating leases construction increased"],
            filters=SearchFilters(tickers=["NEW"]),
            limit=4,
        )
        assert len(only_new) == 4
        assert all(hit.dense_score is None and hit.sparse_score for hit in only_new)


def test_new_keyword_matches_do_not_rescale_an_issuers_existing_evidence() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    provider = LocalHashEmbeddingProvider()
    retriever = HybridRetriever(DenseRetriever(provider), SparseRetriever())
    filters = SearchFilters(tickers=["NVDA"])
    with Session(engine) as session:
        _seed_retrieval_data(session)
        rebuild_embeddings(session, provider)
        query = "data center revenue"
        original = retriever.search(session, query, filters=filters, limit=10)
        new = Document(
            company=session.scalars(select(Company)).one(),
            source_type="sec",
            form_type="10-Q",
            accession_number="new",
            metadata_json={"keyword_only": True},
        )
        for count in range(1, 20):
            new.chunks.append(
                Chunk(
                    element=DocumentElement(document=new, element_type="text"),
                    chunk_text="revenue " * count,
                    chunk_type="text",
                    metadata_json={"ticker": "NVDA"},
                )
            )
        session.add(new)
        session.commit()
        mixed = retriever.search(session, query, filters=filters, limit=10)
        assert any(hit.dense_score is None for hit in mixed)
        retained = [hit for hit in mixed if hit.dense_score is not None]
        assert [(hit.chunk_id, hit.hybrid_score) for hit in retained] == [
            (hit.chunk_id, hit.hybrid_score) for hit in original
        ]
        # Tied partial matches must not all receive the maximum lexical score.
        for chunk in new.chunks:
            chunk.chunk_text = "Revenue fell."
        session.commit()
        tied = retriever.search(session, query, filters=filters, limit=10)
        assert tied[0].chunk_id == original[0].chunk_id
        assert max(hit.hybrid_score or 0 for hit in tied if hit.dense_score is None) < 0.5


@respx.mock
def test_ticker_shortlist_keeps_one_exact_keyword_match_only_when_available() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    provider = LocalHashEmbeddingProvider()
    retriever = HybridRetriever(DenseRetriever(provider), SparseRetriever())
    cutoff = datetime(2026, 5, 10, tzinfo=UTC)
    query = "copper production and sales"
    with Session(engine) as session:
        company = Company(ticker="TEST", cik="0000012345", name="Test Company")

        def add_filing(accession: str, available: datetime, passages: list[str]) -> None:
            document = Document(
                company=company,
                source_type="sec",
                form_type="10-Q",
                accession_number=accession,
                available_at=available,
                metadata_json={"keyword_only": accession == "new"},
            )
            for text in passages:
                document.chunks.append(
                    Chunk(
                        element=DocumentElement(document=document, element_type="text"),
                        chunk_text=text,
                        chunk_type="text",
                        metadata_json={"ticker": "TEST", "available_at": available.isoformat()},
                    )
                )
            session.add(document)
            session.commit()

        add_filing("old", cutoff - timedelta(days=90), [(query + ". ") * 4] * 55)
        rebuild_embeddings(session, provider)
        lead = "Our COPPER production\nand sales rose."
        repeated = "This notice refers to copper production and sales. " * 2
        add_filing("new", cutoff, [repeated, lead])

        def shortlist(phrase: str, as_of: datetime) -> list[RetrievalCandidate]:
            return retriever.search(
                session, phrase, filters=SearchFilters(tickers=["TEST"], as_of=as_of), limit=50
            )

        earlier = cutoff - timedelta(seconds=1)
        before = shortlist(query, earlier)
        assert len(before) == 50 and all(hit.dense_score is not None for hit in before)
        at = shortlist(query, cutoff)
        assert at[:-1] == before[:-1]
        assert at[-1].rank == 50 and at[-1].dense_score is None and at[-1].sparse_score
        assert at[-1].text == lead
        for weak in (
            "copper production",
            "copper production and sale",
            "copper sales and production",
        ):
            assert shortlist(weak, cutoff) == shortlist(weak, earlier)

        rerank = respx.post("https://api.voyageai.com/v1/rerank").respond(
            json={"data": [{"index": 49, "relevance_score": 0.95}]}
        )
        settings = Settings(
            EMBEDDING_PROVIDER="local_hash",
            EMBEDDING_MODEL="local-hash-v1",
            VOYAGE_API_KEY="test-key",
            RERANKER_PROVIDER="voyage",
            RERANK_TOP_N=50,
        )
        result = search_documents(
            session, settings, query=query, filters=SearchFilters(tickers=["TEST"]), top_k=8
        )
        assert rerank.call_count == 1
        request = json.loads(rerank.calls.last.request.content)
        assert request["top_k"] == 8 and len(request["documents"]) == 50
        assert request["documents"][-1] == at[-1].text
        assert result.candidates[0].chunk_id == at[-1].chunk_id


def test_keyword_search_uses_filing_eligibility_and_latest_ignores_the_archive() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    retriever = HybridRetriever(DenseRetriever(LocalHashEmbeddingProvider()), SparseRetriever())
    cutoff = datetime(2026, 5, 10, tzinfo=UTC)
    with Session(engine) as session:
        company = Company(ticker="TEST", cik="0000012345", name="Test Company")
        for accession, days in (
            ("unmarked", -4),
            ("live", -3),
            ("archive", -2),
            ("amendment", -1),
            ("future", 1),
        ):
            available_at = cutoff + timedelta(days=days)
            document = Document(
                company=company,
                source_type="sec",
                form_type="10-Q",
                accession_number=accession,
                filing_date=available_at.date(),
                available_at=available_at,
                is_amendment=accession == "amendment",
                metadata_json={"keyword_only": accession != "unmarked"},
            )
            if accession == "archive":
                document.metadata_json = {
                    "keyword_only": True,
                    "research_archive": {"profile": RESEARCH_ARCHIVE_PROFILE},
                }
            document.chunks.append(
                Chunk(
                    element=DocumentElement(document=document, element_type="text"),
                    chunk_text="Battery storage.",
                    chunk_type="text",
                    metadata_json={"accession_number": accession},
                )
            )
        session.add(company)
        session.commit()
        filters = SearchFilters(ciks=[company.cik], as_of=cutoff, amendment_policy="exclude")
        hits = retriever.search(session, "battery", filters=filters, limit=10)
        assert [hit.metadata["accession_number"] for hit in hits] == ["live"]
        other = filters.model_copy(update={"ciks": ["0000000001"]})
        assert retriever.search(session, "battery", filters=other, limit=10) == []
        query = "TEST latest 10-Q battery"
        processed = preprocess_query(
            query, companies=load_company_references(session), filters=filters
        )
        latest = apply_latest_filing_filter(session, query, processed)
        assert latest.filters.filing_date_from == (cutoff - timedelta(days=3)).date()


def test_postgres_searches_agree_on_eligible_filings() -> None:
    database_url = os.getenv("FDRE_POSTGRES_TEST_URL")
    if not database_url:
        pytest.skip("FDRE_POSTGRES_TEST_URL is required for PostgreSQL retrieval")
    config = Config(Path(__file__).resolve().parents[3] / "alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, "head")

    cutoff = datetime(2025, 6, 1, tzinfo=UTC)
    vector = [0.01] * 512
    dense = DenseRetriever(VoyageEmbeddingProvider(api_key="unused"))
    sparse = SparseRetriever()
    with Session(create_engine(database_url)) as session:
        company = Company(ticker="SCOPE", cik="0000007777", name="Scope Test")
        chunk_ids: dict[str, int] = {}
        archive = {"research_archive": {"profile": RESEARCH_ARCHIVE_PROFILE}}
        for accession, available_at, is_amendment, metadata in (
            ("original", cutoff, False, None),
            ("amendment", cutoff, True, None),
            ("future", cutoff + timedelta(days=1), False, None),
            ("archive", cutoff, False, archive),
        ):
            document = Document(
                company=company,
                source_type="sec",
                form_type="10-K",
                accession_number=accession,
                available_at=available_at,
                is_amendment=is_amendment,
                metadata_json=metadata,
            )
            chunk = Chunk(
                document=document,
                element=DocumentElement(document=document, element_type="text"),
                chunk_text="turbine",
                chunk_type="text",
            )
            chunk.embeddings.append(
                Embedding(provider="voyage", model="voyage-4-large", dimensions=512, vector=vector)
            )
            session.add(chunk)
            session.flush()
            chunk_ids[accession] = chunk.id

        expected: dict[AmendmentPolicy, str] = {"exclude": "original", "only": "amendment"}
        # Exercise the broad vector shortlist, ticker search, and exact-filing search.
        for tickers, accessions in (
            ([], []),
            (["SCOPE"], []),
            (["SCOPE"], ["original", "amendment"]),
        ):
            for policy, accession in expected.items():
                filters = SearchFilters(
                    tickers=tickers,
                    accession_numbers=accessions,
                    ciks=[company.cik],
                    as_of=cutoff,
                    amendment_policy=policy,
                    element_types=["text"],
                )
                matches = dense.search_with_vector(session, vector, filters=filters, limit=10)
                assert [hit.chunk_id for hit in matches] == [chunk_ids[accession]]
                matches = sparse.search(session, "turbine", filters=filters, limit=10)
                assert [hit.chunk_id for hit in matches] == [chunk_ids[accession]]

        keyword_filing = Document(
            company=company,
            source_type="sec",
            form_type="10-K",
            accession_number="new",
            available_at=cutoff,
            metadata_json={"keyword_only": True},
        )
        marked = Chunk(
            document=keyword_filing,
            element=DocumentElement(document=keyword_filing, element_type="text"),
            chunk_text="Turbine construction",
            chunk_type="text",
        )
        session.add(marked)
        session.flush()
        filters = SearchFilters(ciks=[company.cik], as_of=cutoff)
        for query, expected_ids in (
            ("turbine", [marked.id]),
            ("turbine construction", [marked.id]),
            ("turbine damage", []),
        ):
            matches = sparse.search(session, query, filters=filters, limit=10, scope="keyword")
            assert [hit.chunk_id for hit in matches] == expected_ids

        keyword_filing.chunks.append(
            Chunk(
                element=DocumentElement(document=keyword_filing, element_type="text"),
                chunk_text="Construction " * 20,
                chunk_type="text",
            )
        )
        session.flush()
        scoped = SearchFilters(tickers=["SCOPE"], accession_numbers=["new"], as_of=cutoff)
        phrase = sparse.search(session, "turbine construction", filters=scoped, limit=1)
        assert phrase[0].chunk_id == marked.id
        marked.embeddings.append(
            Embedding(provider="voyage", model="voyage-4-large", dimensions=512, vector=vector)
        )
        session.flush()
        assert not sparse.search(session, "turbine", filters=scoped, limit=10, scope="keyword")
        assert sparse.search(session, "turbine", filters=scoped, limit=10, scope="standard")


def test_expand_with_neighbors_adds_adjacent_chunks() -> None:
    from fdre.retrieval.neighbors import expand_with_neighbors

    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        _seed_retrieval_data(session)
        chunks = list(session.scalars(select(Chunk).order_by(Chunk.id)))
        middle = chunks[1]
        hit = RetrievalCandidate(
            chunk_id=middle.id, text=middle.chunk_text, metadata={}, rerank_score=0.9
        )
        statements: list[str] = []
        event.listen(
            engine,
            "before_cursor_execute",
            lambda _conn, _cursor, statement, _params, _context, _many: statements.append(
                statement
            ),
        )
        expanded = expand_with_neighbors(session, [hit], window=1)

        assert {c.chunk_id for c in expanded} == {chunks[0].id, chunks[1].id, chunks[2].id}
        assert len(statements) == 2
        neighbors = [c for c in expanded if c.metadata.get("neighbor_expanded")]
        assert len(neighbors) == 2
        # the original hit is preserved and not flagged as a neighbor
        original = next(c for c in expanded if c.chunk_id == middle.id)
        assert not original.metadata.get("neighbor_expanded")
        # window=0 is a no-op
        assert expand_with_neighbors(session, [hit], window=0) == [hit]


def test_bm25_rank_prefers_lexical_match() -> None:
    from fdre.retrieval.bm25 import bm25_rank

    documents = [
        "the company reported revenue growth in its gaming division",
        "data center revenue accelerated sharply this quarter",
        "general corporate boilerplate language with no signal",
    ]
    order = bm25_rank("data center revenue", documents)
    assert order[0] == 1  # strongest term overlap ranks first
    assert order[-1] == 2  # the boilerplate doc ranks last


def test_reciprocal_rank_fusion_rewards_agreement_and_top_ranks() -> None:
    # id 1 is rank-1 in both lists; id 2 and 3 sit lower / appear in one list each.
    dense = (1.0, [1, 3, 4])
    sparse = (1.0, [1, 2, 5])
    scores = reciprocal_rank_fusion([dense, sparse], k=60)
    ranked = sorted(scores, key=lambda i: -scores[i])
    assert ranked[0] == 1  # agreed top of both lists wins
    assert scores[1] > scores[3] and scores[1] > scores[2]
    # weighting one ranker higher lifts its exclusive ids
    weighted = reciprocal_rank_fusion([(0.1, [1, 3, 4]), (1.0, [2, 1, 5])], k=60)
    assert weighted[2] > weighted[3]


def _candidate(chunk_id: int, text: str) -> RetrievalCandidate:
    return RetrievalCandidate(
        chunk_id=chunk_id, text=text, metadata={"ticker": "AAPL"}, hybrid_score=0.5
    )


@respx.mock
def test_voyage_reranker_orders_by_relevance() -> None:
    respx.post("https://api.voyageai.com/v1/rerank").mock(
        return_value=Response(
            200,
            json={
                "data": [
                    {"index": 2, "relevance_score": 0.95},
                    {"index": 0, "relevance_score": 0.40},
                ]
            },
        )
    )
    candidates = [
        _candidate(10, "supply chain risk"),
        _candidate(11, "incorporated by reference"),
        _candidate(12, "export controls disproportionately impact us"),
    ]
    reranked = VoyageReranker(api_key="test-key", model="rerank-2.5").rerank(
        "export controls", candidates, top_n=2
    )

    # Voyage returns top_k ordered by relevance; index maps back to the input candidate.
    assert [candidate.chunk_id for candidate in reranked] == [12, 10]
    assert reranked[0].rerank_score == 0.95
    assert [candidate.rank for candidate in reranked] == [1, 2]


def test_reranker_from_settings_voyage() -> None:
    with_key = Settings.model_construct(
        reranker_provider="voyage", reranker_model="rerank-2.5", voyage_api_key="k"
    )
    assert isinstance(reranker_from_settings(with_key), VoyageReranker)

    without_key = Settings.model_construct(
        reranker_provider="voyage", reranker_model="rerank-2.5", voyage_api_key=None
    )
    with pytest.raises(ValueError):
        reranker_from_settings(without_key)
