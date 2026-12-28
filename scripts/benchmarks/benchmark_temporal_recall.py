"""Replay no-ticker dense search locally. See docs/evaluations/temporal_recall.md."""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime
from math import hypot
from pathlib import Path

from pgvector import HalfVector
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from apps.api.app.models import Chunk, Company, Document, DocumentElement, Embedding
from fdre.evals.temporal_entailment import DATA, Source, load_excerpts
from fdre.indexing.embeddings import VoyageEmbeddingProvider
from fdre.retrieval.dense import DenseRetriever
from fdre.retrieval.query import SearchFilters


def excerpts() -> list[Source]:
    by_accession: dict[str, Source] = {}
    results = DATA / "results"
    cohorts = [results / f"temporal-hybrid-v{version}" for version in range(1, 11)]
    for directory in [DATA, results / "temporal-nli-v1", *cohorts]:
        deals, pending = load_excerpts(directory)
        for row in [*deals, *pending.values()]:
            previous = by_accession.setdefault(row.accession, row)
            if (previous.available_at, previous.text) != (row.available_at, row.text):
                raise ValueError(f"Conflicting excerpts for {row.accession}")
    return [by_accession[key] for key in sorted(by_accession)]


def load_temporary_tables(
    session: Session, documents: list[Source], vectors: list[list[float]]
) -> None:
    # Shadow the migrated tables, including their indexes. Explicit IDs leave sequences alone.
    session.execute(text("SET LOCAL search_path = pg_temp, public"))
    for table in (Company, Document, DocumentElement, Chunk, Embedding):
        name = table.__tablename__
        session.execute(text(f"CREATE TEMP TABLE {name} (LIKE public.{name} INCLUDING ALL)"))
    companies: dict[int, Company] = {}
    for i, (row, vector) in enumerate(zip(documents, vectors, strict=True), 1):
        if row.cik not in companies:
            companies[row.cik] = Company(id=i, cik=str(row.cik), name=str(row.cik))
        document = Document(
            id=i,
            company=companies[row.cik],
            source_type="sec",
            form_type=row.form,
            accession_number=row.accession,
            available_at=row.available_at,
            accepted_at=row.available_at,
        )
        chunk = Chunk(
            id=i,
            document=document,
            chunk_type="text",
            chunk_text=row.text,
            element=DocumentElement(id=i, document=document, element_type="text"),
        )
        # Exercise the partial halfvec index. All vectors come from the same local model.
        chunk.embeddings.append(
            Embedding(
                id=i, provider="voyage", model="voyage-4-large", dimensions=512, vector=vector
            )
        )
        session.add(chunk)
    session.flush()
    for name in ("companies", "documents", "chunks", "embeddings"):
        session.execute(text(f"ANALYZE pg_temp.{name}"))


def unit(vector: list[float]) -> list[float]:
    length = hypot(*vector)
    return [x / length for x in vector]


def measure(
    session: Session,
    documents: list[Source],
    vectors: list[list[float]],
    questions: dict[str, list[float]],
    year: int,
    *,
    screen: bool,
) -> dict[str, int]:
    from revision_index.replay import Query, Reference, replay, summarize
    from revision_index.retrieval import Document as Version
    from revision_index.retrieval import VectorIndex

    cutoff = datetime(year, 1, 1, tzinfo=UTC)
    selected = set(range(len(documents)))
    filters = SearchFilters(as_of=cutoff)
    if screen:
        eligible = [i for i, row in enumerate(documents) if row.available_at <= cutoff]
        selected = set(sorted(eligible, key=lambda i: documents[i].available_at)[-20:])
        filters.accession_numbers = sorted(documents[i].accession for i in selected)
    index = VectorIndex(
        (
            Version(f"{i + 1:06}", 1, int(documents[i].available_at.timestamp()), unit(vectors[i]))
            for i in sorted(selected)
        ),
        dimension=512,
    )
    dense = DenseRetriever(VoyageEmbeddingProvider(api_key="unused"))
    observed = {}
    queries = []
    for key, vector in questions.items():
        queries.append(Query(key, int(cutoff.timestamp()), unit(vector)))
        hits = dense.search_with_vector(session, vector, filters=filters, limit=50)
        observed[key] = [Reference(f"{hit.chunk_id:06}", 1) for hit in hits]

    result = {"year": year, "queries": len(queries), "empty": sum(not v for v in observed.values())}
    for k in (5, 50):
        report = replay(index, queries, k=k, observed={q: v[:k] for q, v in observed.items()})
        stats = summarize(report)
        if stats["observed_invalid"]:
            raise ValueError("Received an ineligible passage")
        result[f"hits_{k}"] = stats["observed_overlap"]
        result[f"possible_{k}"] = stats["as_of_hits"]
        result[f"short_{k}"] = sum(
            len(row["observed"]) < len(row["as_of"]) for row in report["queries"]
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    args = parser.parse_args()
    url = make_url(os.environ["FDRE_POSTGRES_TEST_URL"])
    if (
        url.get_backend_name() != "postgresql"
        or url.host not in ("127.0.0.1", "localhost")
        or url.query
    ):
        parser.error("Use a local PostgreSQL test database without URL options")

    from examples.minilm import encode

    documents = excerpts()
    prompts = [
        row
        for line in (DATA / "retrieval_benchmark.jsonl").read_text().splitlines()
        if (row := json.loads(line))["split"] == "development"
    ]
    texts = [d.text for d in documents] + [q["question"] for q in prompts]
    padded = [HalfVector(v + [0.0] * 128).to_list() for v in encode(texts, args.cache)]
    vectors = padded[: len(documents)]
    questions = dict(
        zip((q["question_id"] for q in prompts), padded[len(documents) :], strict=True)
    )
    if len(questions) != len(prompts):
        raise ValueError("Duplicate development question ID")
    with Session(create_engine(url)) as session:
        load_temporary_tables(session, documents, vectors)
        for screen, years in [(False, range(2020, 2027)), (True, [2022, 2024, 2026])]:
            for year in years:
                counts = measure(session, documents, vectors, questions, year, screen=screen)
                print(
                    json.dumps(
                        {
                            "scope": "latest20" if screen else "date",
                            "excerpts": len(documents),
                            **counts,
                        }
                    )
                )


if __name__ == "__main__":
    main()
