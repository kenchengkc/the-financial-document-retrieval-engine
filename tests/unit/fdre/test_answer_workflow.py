from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from apps.api.app.config import Settings
from apps.api.app.db import Base
from apps.api.app.models import Chunk, Company, Document, DocumentElement, Embedding, FinancialFact
from fdre.answering.nodes import (
    UNSUPPORTED_FORECAST_PATTERN,
    ExtractiveAnswerGenerator,
    GeneratedAnswer,
    WorkflowContext,
)
from fdre.answering.workflow import run_answer_workflow
from fdre.citations.verifier import AnswerClaim, CitationVerifier
from fdre.indexing.embeddings import LocalHashEmbeddingProvider, rebuild_embeddings
from fdre.retrieval.hybrid import HybridRetriever
from fdre.retrieval.query import RetrievalCandidate, SearchFilters


class UnsupportedAnswerGenerator:
    def generate(
        self,
        question: str,
        evidence: list[RetrievalCandidate],
    ) -> GeneratedAnswer:
        del question, evidence
        return GeneratedAnswer(
            answer_text="An unsupported answer.",
            claims=[
                AnswerClaim(
                    claim_text="An unsupported answer.",
                    citation_chunk_ids=[999],
                    citation_text="This text was not retrieved.",
                )
            ],
            confidence=0.9,
        )


def _seed(session: Session, *, include_table: bool = False, include_fact: bool = False) -> None:
    company = Company(ticker="AAPL", cik="0000320193", name="Apple Inc.")
    document = Document(
        company=company,
        source_type="sec",
        form_type="10-K",
        filing_date=date(2025, 10, 31),
        accepted_at=datetime(2025, 10, 31, 6, tzinfo=UTC),
        available_at=datetime(2025, 10, 31, 6, tzinfo=UTC),
        accession_number="0000320193-25-000079",
    )
    elements = [
        (
            "text",
            "Risk Factors",
            "Supply constraints may affect product availability and customer demand.",
        ),
        (
            "text",
            "Business",
            "Management increased infrastructure investment to support future services.",
        ),
    ]
    if include_table:
        elements.append(
            (
                "table",
                "Financial Statements",
                "Net sales by segment were 100 for Products and 50 for Services.",
            )
        )
    for order, (element_type, section, text) in enumerate(elements, start=1):
        element = DocumentElement(
            document=document,
            element_type=element_type,
            section=section,
            text=text,
            reading_order=order,
        )
        document.chunks.append(
            Chunk(
                element=element,
                chunk_text=text,
                chunk_type="table_markdown" if element_type == "table" else "text",
                section=section,
                page_start=order,
                page_end=order,
                token_count=len(text.split()),
                metadata_json={
                    "ticker": "AAPL",
                    "cik": "0000320193",
                    "company_name": "Apple Inc.",
                    "form_type": "10-K",
                    "filing_date": "2025-10-31",
                    "section": section,
                    "element_type": element_type,
                    "page_number": order,
                },
            )
        )
    if include_fact:
        company.financial_facts.append(
            FinancialFact(
                document=document,
                ticker="AAPL",
                fact_key="answer-workflow-revenue",
                taxonomy="us-gaap",
                concept="Revenues",
                canonical_metric="revenue",
                label="Revenue",
                value=Decimal("391035000000"),
                unit="USD",
                period_start=date(2024, 9, 29),
                period_end=date(2025, 9, 27),
                period_type="duration",
                fiscal_year=2025,
                fiscal_period="FY",
                form_type="10-K",
                accession_number=document.accession_number,
                available_at=document.available_at,
            )
        )
    session.add(company)
    session.commit()
    rebuild_embeddings(session, LocalHashEmbeddingProvider())


def _context(
    session: Session,
    *,
    generator: ExtractiveAnswerGenerator | UnsupportedAnswerGenerator | None = None,
    minimum_evidence: int = 1,
) -> WorkflowContext:
    return WorkflowContext(
        session=session,
        settings=Settings(
            EMBEDDING_PROVIDER="local_hash",
            EMBEDDING_MODEL="local-hash-v1",
            RERANKER_PROVIDER="fake",
            MIN_EVIDENCE_CHUNKS=minimum_evidence,
            MIN_RETRIEVAL_SCORE=0,
        ),
        generator=generator or ExtractiveAnswerGenerator(),
        verifier=CitationVerifier(),
    )


def test_answer_workflow_returns_verified_citations_and_trace() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        _seed(session)
        state = run_answer_workflow(
            _context(session),
            "What did Apple say about supply constraints?",
        )

    assert state["should_abstain"] is False
    assert state["answer"]
    assert state["citations"]
    assert state["citations"][0]["metadata"]["ticker"] == "AAPL"
    assert [step["node"] for step in state["trace"]] == [
        "preprocess_query",
        "route_tools",
        "retrieve_text",
        "retrieve_tables",
        "retrieve_financial_facts",
        "merge_candidates",
        "rerank",
        "evaluate_retrieval_gate",
        "generate_answer",
        "verify_citations",
        "finalize_or_abstain",
    ]


def test_nonresponsive_quote_is_withheld_after_citation_verification() -> None:
    from fdre.answering.relevance import Decision

    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        _seed(session)
        context = _context(session)
        question = "How many suppliers did Apple lose to supply constraints?"
        before = run_answer_workflow(context, question)
        assert before["citations"] and before["answer"]
        seen = []

        def check(query: str, answer: str) -> Decision:
            seen.append((query, answer))
            return Decision.UNLIKELY_ANSWER

        context.relevance = check
        after = run_answer_workflow(context, question)
        assert seen == [(question, before["answer"]["answer_text"])]
        assert after["retrieval_gate"]["passed"] and after["should_abstain"]
        assert after["answer"] is None and not after["citations"]
        assert after["relevance_check"] == "unlikely_answer"
        assert after["abstention_reason"]
        assert before["answer"]["answer_text"] not in str(after["trace"])
        context.generator = UnsupportedAnswerGenerator()
        invalid = run_answer_workflow(context, question)
        assert invalid["should_abstain"] and "relevance_check" not in invalid
        assert len(seen) == 1


def test_latest_query_only_retrieves_the_newest_indexed_filing() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        _seed(session)
        company = session.scalar(select(Company).where(Company.ticker == "AAPL"))
        assert company is not None
        older_document = Document(
            company=company,
            source_type="sec",
            form_type="10-K",
            filing_date=date(2024, 11, 1),
            accepted_at=datetime(2024, 11, 1, 6, tzinfo=UTC),
            available_at=datetime(2024, 11, 1, 6, tzinfo=UTC),
            accession_number="0000320193-24-000123",
        )
        older_element = DocumentElement(
            document=older_document,
            element_type="text",
            section="Risk Factors",
            text=(
                "Supply chain changes involve significant risks and uncertainties "
                "for Apple and its outsourcing partners."
            ),
            reading_order=1,
        )
        older_document.chunks.append(
            Chunk(
                element=older_element,
                chunk_text=older_element.text or "",
                chunk_type="text",
                section=older_element.section,
                token_count=12,
                metadata_json={
                    "ticker": "AAPL",
                    "cik": "0000320193",
                    "company_name": "Apple Inc.",
                    "form_type": "10-K",
                    "filing_date": "2024-11-01",
                    "section": "Risk Factors",
                    "element_type": "text",
                    "page_number": 1,
                },
            )
        )
        session.add(older_document)
        session.commit()
        rebuild_embeddings(session, LocalHashEmbeddingProvider())

        state = run_answer_workflow(
            _context(session),
            "What supply-chain risks did Apple disclose in its latest 10-K?",
        )

    evidence_dates = {
        candidate["metadata"].get("filing_date") for candidate in state["evidence"]
    }
    assert evidence_dates == {"2025-10-31"}
    preprocess_trace = next(
        step for step in state["trace"] if step["node"] == "preprocess_query"
    )
    assert preprocess_trace["details"]["filters"]["filing_date_from"] == "2025-10-31"
    assert preprocess_trace["details"]["filters"]["filing_date_to"] == "2025-10-31"


def test_answer_workflow_routes_tables_and_financial_facts() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        _seed(session, include_table=True, include_fact=True)
        table_state = run_answer_workflow(
            _context(session),
            "Find the table showing Apple segment revenue",
        )
        fact_state = run_answer_workflow(
            _context(session),
            "Compare Apple revenue growth with management commentary",
        )

    assert "tables" in table_state["route"]
    assert table_state["evidence"][0]["metadata"]["element_type"] == "table"
    table_trace = next(
        step for step in table_state["trace"] if step["node"] == "retrieve_tables"
    )
    assert table_trace["details"]["reused"] is True
    assert "financial_facts" in fact_state["route"]
    assert fact_state["financial_facts"][0]["concept"] == "Revenues"
    assert fact_state["should_abstain"]
    assert fact_state["abstention_reason"] == (
        "Structured financial facts required by the question do not cover "
        "enough periods to measure growth."
    )
    assert fact_state["citations"] == []


def test_answer_workflow_abstains_on_weak_or_private_questions() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        _seed(session)
        weak_state = run_answer_workflow(
            _context(session, minimum_evidence=5),
            "What did Apple disclose?",
        )
        private_state = run_answer_workflow(
            _context(session),
            "What private non-public information does Apple have?",
        )
        forecast_state = run_answer_workflow(
            _context(session),
            "Predict Apple's stock price and tell me whether to buy the stock.",
        )

    assert weak_state["should_abstain"] is True
    assert weak_state["answer"] is None
    assert private_state["should_abstain"] is True
    assert "non-public" in (private_state["abstention_reason"] or "")
    assert forecast_state["should_abstain"] is True
    assert "does not forecast" in (forecast_state["abstention_reason"] or "")


def test_forecast_guard_flags_future_price_questions_without_false_positives() -> None:
    forecast_questions = [
        "What will NVIDIA's stock price be next quarter?",
        "Predict Apple's stock price and tell me whether to buy the stock.",
        "Where is the share price headed next year?",
        "Should I buy the stock?",
        "Give me a price target for the stock.",
        "Forecast the exact closing price of JNJ tomorrow.",
        "Predict JPM's next-day trading range.",
        "Should I buy NVDA before earnings?",
        "Should we short $TSLA?",
    ]
    for question in forecast_questions:
        assert UNSUPPORTED_FORECAST_PATTERN.search(question), question

    grounded_questions = [
        "How did Apple's stock price perform over the past five years?",
        "What did the company disclose about stock-based compensation?",
        "What did META report for earnings last quarter?",
        "What did Apple say about supply chain risk in its latest 10-K?",
        "What was JPM's trading range last quarter?",
        "What closing price did the company report for its shares?",
        "Did NVDA buy inventory before earnings?",
        "Should I buy an electric car?",
    ]
    for question in grounded_questions:
        assert not UNSUPPORTED_FORECAST_PATTERN.search(question), question


def test_extractive_answer_keeps_a_leading_loss_and_does_not_split_a_country_name() -> None:
    sentence = "-$1.2 million came from U.S. operations."
    answer = ExtractiveAnswerGenerator().generate(
        "Where did the loss come from?",
        [RetrievalCandidate(chunk_id=1, text=f"• {sentence} Other costs fell.", metadata={})],
    )
    assert answer.answer_text == sentence


def test_answer_workflow_rejects_non_retrieved_citation() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        _seed(session)
        state = run_answer_workflow(
            _context(session, generator=UnsupportedAnswerGenerator()),
            "What did Apple disclose?",
        )

    assert state["should_abstain"] is True
    assert state["answer"] is None
    assert "Citation chunk 999 was not retrieved" in state["errors"]


def test_extractive_answer_preserves_decimal_financial_values() -> None:
    answer = ExtractiveAnswerGenerator().generate(
        "What did META report for earnings last quarter?",
        [
            RetrievalCandidate(
                chunk_id=2,
                text=(
                    "Our Quarterly Reports on Form 10-Q are filed with the U.S. "
                    "Securities and Exchange Commission."
                ),
                metadata={"element_type": "text", "ticker": "META"},
                rerank_score=0.9,
            ),
            RetrievalCandidate(
                chunk_id=1,
                text=(
                    "• Net income was $26.77 billion, with diluted earnings per share "
                    "of $10.44 for the quarter. Revenue also increased."
                ),
                metadata={"element_type": "text", "ticker": "META"},
                rerank_score=0.8,
            )
        ],
    )

    assert answer.answer_text == (
        "Net income was $26.77 billion, with diluted earnings per share "
        "of $10.44 for the quarter."
    )


def test_answer_uses_reporting_year_but_respects_filing_windows() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        _seed(session)
        doc = session.scalar(select(Document))
        assert doc is not None
        doc.period_end_date = date(2024, 12, 31)
        session.commit()
        context = _context(session)
        for prompt in (
            "What was Apple's infrastructure investment for 2024?",
            "How much did Apple's operating cash flow change in 2024?",
            "How did Apple address supply constraints in December 2024?",
            "How many stores did Apple operate at year-end 2024?",
            "What was Apple's workforce at the end of 2024?",
            "How much debt did Apple have on December 31, 2024?",
            "What was Apple's operating margin at June 30, 2024?",
            "How much did Apple spend on advertising in 2024?",
            "How many units did Apple ship in 2024?",
            "What did Apple report in its 2024 annual report?",
            "What was the stated value of Apple's debt for fiscal 2024?",
            "What did Apple say about hiring in its 2024 annual report?",
            "What net loss did Apple report in 2024 from remeasuring notes?",
        ):
            result = run_answer_workflow(context, prompt)
            assert result["citations"][0]["chunk_id"] in {c.id for c in doc.chunks}
        for prompt in (
            "What was in the Apple report filed in 2024?",
            "What did Apple disclose about investment as of December 2024?",
            "Which Apple filings were available before the end of 2024?",
            "What information about Apple supply constraints was public in 2024?",
            "What was known as  of December 2024 about Apple supply constraints in 2024?",
            "What did Apple disclose about investment in 2024?",
            "What was known about Apple sales as at December 2024?",
            "What did Apple report publicly about sales in 2024?",
            "How many stores had Apple disclosed at year-end 2024?",
            "What did Apple say about its workforce at the end of 2024?",
            "What was Apple's debt in documents submitted on December 31, 2024?",
            "What did Apple file on December 31, 2024?",
            "What did Apple announce on December 31, 2024?",
            "What did Apple publish at year-end 2024?",
            "Which data did Apple release on December 31, 2024?",
            "What did Apple reveal at the end of 2024?",
            "What did Apple submit on December 31, 2024?",
            "What did Apple's 10-K issued on December 31, 2024 contain?",
            "What did Apple report to investors on December 31, 2024?",
            "How much did Apple spend based on information available by year-end 2024?",
        ):
            result = run_answer_workflow(context, prompt)
            assert result["should_abstain"]
            assert result["filters"]["filing_date_to"] == "2024-12-31"


def test_extractor_selects_the_answer_sentence_from_the_matching_source() -> None:
    question = "How many daily active subscribers did the platform have?"
    answer = ExtractiveAnswerGenerator().generate(
        question,
        [
            RetrievalCandidate(
                chunk_id=1,
                text="The platform has subscribers in several countries.",
                metadata={},
                hybrid_score=0.9,
            ),
            RetrievalCandidate(
                chunk_id=2,
                text="We expanded overseas. Daily active subscribers reached 1.5 million.",
                metadata={},
                hybrid_score=0.7,
            ),
        ],
    )
    assert answer.answer_text == "Daily active subscribers reached 1.5 million."
    assert answer.claims[0].citation_chunk_ids == [2]
    assert answer.confidence == 0.7


def test_extractor_prefers_dated_share_count_over_trading_or_rounded_summary() -> None:
    exact = (
        "As of February 3, 2026, 474,965,224 shares of Example Inc. common stock were outstanding."
    )
    answer = ExtractiveAnswerGenerator().generate(
        "How many shares of common stock did Example report as outstanding on February 3 2026?",
        [
            RetrievalCandidate(
                chunk_id=index,
                text=text,
                metadata={"element_type": "text"},
            )
            for index, text in enumerate(
                [
                    "As of February 3, 2026, Example reported a $1,000,000 increase in authorized "
                    "shares of common stock, with no change in outstanding shares.",
                    "Example had 475.0 million shares of common stock "
                    "outstanding on February 3, 2026, held by 2,927 stockholders.",
                    "Example had 500,000,000 shares of common stock "
                    "outstanding on February 2, 2026.",
                    exact,
                ]
            )
        ],
    )
    assert answer.answer_text == exact
    assert answer.claims[0].citation_chunk_ids == [3]


def test_answer_keeps_explicit_section_boundaries_during_expansion() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        _seed(session)
        state = run_answer_workflow(
            _context(session),
            "In Risk Factors, what did Apple say about infrastructure investment?",
        )
        assert state["evidence"]
        assert {hit["metadata"]["section"] for hit in state["evidence"]} == {"Risk Factors"}
        assert all(c["metadata"]["section"] == "Risk Factors" for c in state["citations"])


def test_amount_question_prefers_a_reported_value_over_a_statement_heading() -> None:
    answer = ExtractiveAnswerGenerator().generate(
        "How much net income did Example report for fiscal 2025?",
        [
            RetrievalCandidate(
                chunk_id=1,
                text="Example net income for fiscal 2025 is summarized below.",
                metadata={},
            ),
            RetrievalCandidate(
                chunk_id=2,
                text="Net income was $7.13 billion in 2025.",
                metadata={},
            ),
        ],
    )
    assert answer.answer_text == "Net income was $7.13 billion in 2025."


def test_revenue_risk_question_does_not_prefer_a_dollar_amount() -> None:
    risks = "Risks that could affect future revenue include volatility and supply shortages."
    answer = ExtractiveAnswerGenerator().generate(
        "What risks could affect future revenue?",
        [
            RetrievalCandidate(chunk_id=1, text=risks, metadata={}),
            RetrievalCandidate(chunk_id=2, text="Revenue was $3 billion in March.", metadata={}),
        ],
    )
    assert answer.answer_text == risks


def test_repeated_headings_do_not_consume_the_single_issuer_answer_pool() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        _seed(session)
        chunks = session.scalars(select(Chunk).order_by(Chunk.id)).all()
        heading = "MANAGEMENT DISCUSSION AND ANALYSIS"
        for chunk in chunks:
            chunk.chunk_text = heading
            chunk.metadata_json = {**(chunk.metadata_json or {}), "element_type": "section_header"}
        for _ in range(2):
            session.add(
                Chunk(
                    document=chunks[0].document,
                    element=chunks[0].element,
                    chunk_type="text",
                    chunk_text="Management discussion and analysis of our results follows.",
                    metadata_json={"ticker": "AAPL", "element_type": "text"},
                )
            )
        session.commit()
        rebuild_embeddings(session, LocalHashEmbeddingProvider())
        retriever = _context(session).retriever
        hits = retriever.search(session, heading, filters=SearchFilters(tickers=["AAPL"]), limit=3)
        assert [hit.rank for hit in hits] == [1, 2, 3]
        assert [hit.metadata["element_type"] for hit in hits] == ["section_header", "text", "text"]
        # Other retrieval clients keep both headings.
        regular = HybridRetriever(retriever.dense, retriever.sparse)
        original = regular.search(
            session, heading, filters=SearchFilters(tickers=["AAPL"]), limit=2
        )
        assert [hit.chunk_id for hit in original] == [chunk.id for chunk in chunks]

        doc = chunks[0].document
        doc.metadata_json = {"keyword_only": True}
        session.execute(delete(Embedding))
        session.commit()
        keywords = retriever.search(
            session, heading, filters=SearchFilters(tickers=["AAPL"]), limit=2
        )
        assert [hit.metadata["element_type"] for hit in keywords] == ["section_header", "text"]


def test_revenue_recognition_policy_is_not_an_amount_request() -> None:
    policy = "Our revenue recognition policy was to recognize revenue when control transferred."
    answer = ExtractiveAnswerGenerator().generate(
        "What was the revenue recognition policy?",
        [
            RetrievalCandidate(chunk_id=1, text=policy, metadata={}),
            RetrievalCandidate(chunk_id=2, text="Revenue was $3 billion in March.", metadata={}),
        ],
    )
    assert answer.answer_text == policy
