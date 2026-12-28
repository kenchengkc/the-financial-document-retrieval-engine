"""Measure how often a filing screen loses companies to candidate selection."""

from __future__ import annotations

import argparse
import hashlib
import json
from array import array
from datetime import datetime
from pathlib import Path

from pgvector import HalfVector
from sqlalchemy import insert, select, text
from sqlalchemy.orm import Session

from apps.api.app.models import Chunk, Company, Document, DocumentElement, Embedding
from fdre.chunking.element_chunker import rebuild_document_chunks
from fdre.evals.temporal_entailment import DATA
from fdre.indexing.embeddings import VoyageEmbeddingProvider
from fdre.parsing.html_filing_parser import HtmlFilingParser
from fdre.research.hu5_filing_snapshot import load_hu5_filing_snapshot
from fdre.research.screen import ResearchScreenPlan, execute_research_screen
from fdre.retrieval.dense import DenseRetriever
from fdre.retrieval.query import RetrievalCandidate, SearchFilters
from scripts.benchmarks.benchmark_latency import CROSS_SECTIONAL_QUERIES
from scripts.benchmarks.benchmark_temporal_recall import local_session, unit

WINDOWS = [
    ("2025-02-10", ["10-K"]),
    ("2025-03-31", ["10-K", "10-Q"]),
    ("2025-08-31", ["10-Q"]),
    ("2025-08-31", ["10-K", "10-Q"]),
]


def load_filings(session: Session, html: Path) -> None:
    sources: dict[tuple[str | None, str], Path] = {
        (path.parent.parent.name.upper(), hashlib.sha256(path.read_bytes()).hexdigest()): path
        for path in html.glob("*/10[qk]/*.html")
    }
    filings = [
        row for row in load_hu5_filing_snapshot() if (row.ticker, row.sha256_hash) in sources
    ]
    if len(filings) != 47:
        raise ValueError(f"Expected 47 matching filings, found {len(filings)}. Check --html.")
    parser = HtmlFilingParser()
    for row in sorted(filings, key=lambda r: r.accession_number):
        path = sources[row.ticker, row.sha256_hash]
        company = session.scalar(select(Company).where(Company.cik == row.cik))
        doc = Document(
            company=company or Company(cik=row.cik, ticker=row.ticker, name=row.ticker),
            source_type="sec",
            form_type=row.form_type,
            accession_number=row.accession_number,
            period_end_date=row.period_end_date,
            filing_date=row.available_at.date(),
            accepted_at=row.accepted_at,
            available_at=row.available_at,
            is_amendment=row.is_amendment,
            sha256_hash=row.sha256_hash,
        )
        doc.elements = [
            DocumentElement(
                element_type=e.element_type,
                section=e.section,
                reading_order=e.reading_order,
                text=e.text,
                markdown=e.markdown,
                json_payload=e.metadata,
                page_number=e.page_number,
            )
            for e in parser.parse_file(path)
        ]
        session.add(doc)
        session.flush()
        rebuild_document_chunks(session, doc.id)
        session.expunge_all()


def prompts() -> list[str]:
    questions = list(CROSS_SECTIONAL_QUERIES)
    for line in (DATA / "cross_sectional_benchmark.v2.development.jsonl").read_text().splitlines():
        plan = json.loads(line)["metadata"]["screen_plan"]
        if plan.get("semantic_query") and not plan.get("conditions"):
            questions.append(plan["semantic_query"])
    return list(dict.fromkeys(questions))


def index_passages(session: Session, cache: Path) -> dict[int, array[float]]:
    from examples.minilm import encode

    ids, texts = zip(
        *session.execute(select(Chunk.id, Chunk.chunk_text).order_by(Chunk.id)), strict=True
    )
    if len(ids) != 63943:
        raise ValueError(f"Expected 63,943 passages, found {len(ids)}")
    normalized = {}
    pending = []
    for i, (key, v) in enumerate(zip(ids, encode(list(texts), cache), strict=True), 1):
        # Quantize once. Keep a compact reference vector instead of decoding
        # every database vector again for each screen window.
        vector = HalfVector(v + [0.0] * 128).to_list()
        normalized[key] = array("f", unit(vector))
        pending.append(
            {
                "chunk_id": key,
                "provider": "voyage",
                "model": "voyage-4-large",
                "dimensions": 512,
                "vector": vector,
            }
        )
        if len(pending) == 512 or i == len(ids):
            session.execute(insert(Embedding), pending)
            pending.clear()
    session.execute(text("ANALYZE pg_temp.embeddings"))
    return normalized


def measure_window(
    session: Session,
    day: str,
    forms: list[str],
    vectors: dict[str, list[float]],
    passages: dict[int, array[float]],
) -> None:
    from revision_index.retrieval import Document as Version
    from revision_index.retrieval import VectorIndex

    cutoff = datetime.fromisoformat(day + "T23:59:59+00:00")
    # The latest filing per issuer is independent of candidate selection.
    filings = session.scalars(
        select(Document)
        .where(
            Document.available_at <= cutoff,
            Document.form_type.in_(forms),
            Document.is_amendment.is_(False),
        )
        .order_by(Document.period_end_date, Document.available_at, Document.accession_number)
    )
    selected = set({d.company_id: d.accession_number for d in filings}.values())
    dense = DenseRetriever(VoyageEmbeddingProvider(api_key="unused"))

    def search(query: str, filters: SearchFilters, limit: int) -> list[RetrievalCandidate]:
        if filters.tickers or limit != 50 or selected != set(filters.accession_numbers):
            raise ValueError("Unexpected screen scope or candidate limit")
        return dense.search_with_vector(session, vectors[query], filters=filters, limit=limit)

    rows = session.execute(
        select(Chunk.id, Document.available_at, Company.ticker)
        .join(Document, Document.id == Chunk.document_id)
        .join(Company, Company.id == Document.company_id)
        .where(Document.accession_number.in_(selected))
    )
    issuers = {}
    versions = []
    for key, at, ticker in rows:
        issuers[f"{key:07}"] = ticker
        versions.append(Version(f"{key:07}", 1, int(at.timestamp()), passages[key]))
    index = VectorIndex(versions, dimension=512)
    exact = index.search_many(
        [unit(v) for v in vectors.values()], [int(cutoff.timestamp())] * len(vectors), k=50
    )
    for query, hits in zip(vectors, exact, strict=True):
        plan = ResearchScreenPlan(as_of=cutoff, form_types=forms, semantic_query=query)
        result = execute_research_screen(session, plan, semantic_search=search)
        if result.manifest.semantic_search_calls != 1:
            raise ValueError("Expected one semantic search")
        expected = list(dict.fromkeys(issuers[hit.id] for hit in hits))[: plan.limit]
        got = [r.ticker for r in result.rows]
        print(
            json.dumps(
                {
                    "day": day,
                    "forms": forms,
                    "query": query,
                    "candidates": result.manifest.semantic_candidate_count,
                    "issuers": got,
                    "expected": expected,
                    "missing": sorted(set(expected) - set(got)),
                    "extra": sorted(set(got) - set(expected)),
                }
            )
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--html", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    args = parser.parse_args()
    from examples.minilm import encode

    questions = prompts()
    vectors = {
        q: HalfVector(v + [0.0] * 128).to_list()
        for q, v in zip(questions, encode(questions, args.cache), strict=True)
    }
    with local_session() as session:
        load_filings(session, args.html)
        passages = index_passages(session, args.cache)
        for day, forms in WINDOWS:
            measure_window(session, day, forms, vectors, passages)


if __name__ == "__main__":
    main()
