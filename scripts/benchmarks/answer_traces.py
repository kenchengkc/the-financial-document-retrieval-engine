"""Export development-only retrieval-to-answer traces for Revision Index."""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from apps.api.app.config import Settings
from apps.api.app.db import create_db_engine
from apps.api.app.models import Embedding
from fdre.answering.nodes import ExtractiveAnswerGenerator, WorkflowContext
from fdre.citations.verifier import CitationVerifier
from fdre.evals.answer_snapshot import write_snapshot
from fdre.evals.answer_trace import claim_contains_reference, trace_answer
from fdre.evals.datasets import EvalQuestion, load_jsonl_dataset
from scripts.benchmarks.eval_guard import require_neon_optin


def export(
    context: WorkflowContext,
    questions: list[EvalQuestion],
    cutoff: int,
    destination: Path,
) -> None:
    """Publish only complete runs, after reading every trace back from the local store."""
    import mlflow

    if not questions:
        raise ValueError("no development questions")
    if destination.exists():
        raise FileExistsError(destination)
    provider = context.retriever.dense.provider
    indexed = context.session.scalar(
        select(Embedding.id)
        .where(
            Embedding.provider == provider.name,
            Embedding.model == provider.model,
            Embedding.dimensions == provider.dimensions,
        )
        .limit(1)
    )
    if indexed is None:
        raise ValueError(f"no indexed embeddings for {provider.name}/{provider.model}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        out = work / "export"
        out.mkdir()
        with (
            (out / "corpus.jsonl").open("x", encoding="utf-8", newline="\n") as corpus,
            (out / "queries.jsonl").open("x", encoding="utf-8", newline="\n") as queries,
        ):
            snapshot, evaluation = write_snapshot(
                context.session, questions, cutoff, corpus=corpus, queries=queries
            )
        mlflow.set_tracking_uri(f"sqlite:///{work / 'traces.db'}")
        experiment = mlflow.create_experiment("fdre", artifact_location=(work / "data").as_uri())
        mlflow.set_experiment(experiment_id=experiment)
        client = mlflow.MlflowClient()
        ids = []
        with (out / "claims.jsonl").open("x", encoding="utf-8") as claims:
            for question in questions:
                assert question.question_id is not None
                trace_id, state = trace_answer(
                    context,
                    question.question,
                    query_id=question.question_id,
                    cutoff=cutoff,
                    snapshot=snapshot,
                    evaluation=evaluation,
                )
                ids.append(trace_id)
                row = {
                    "query_id": question.question_id,
                    "trace_id": trace_id,
                    "claim_contains_reference": claim_contains_reference(
                        context.session, question, state
                    ),
                }
                claims.write(json.dumps(row) + "\n")
        mlflow.flush_trace_async_logging()
        with (out / "traces.jsonl").open("x", encoding="utf-8") as traces:
            for trace_id in ids:
                trace = client.get_trace(trace_id, display=False)
                if trace.info.trace_id != trace_id or len(trace.data.spans) != 3:
                    raise ValueError(f"incomplete MLflow trace {trace_id}")
                # MLflow also records the OS user, Git remote and artifact paths.
                trace.info.tags.clear()
                metadata = trace.info.trace_metadata
                for key in list(metadata):
                    if key != "mlflow.trace_schema.version":
                        del metadata[key]
                traces.write(trace.to_json() + "\n")
        out.rename(destination)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path, nargs="+")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--cutoff", type=datetime.fromisoformat, required=True)
    args = parser.parse_args()
    if args.cutoff.utcoffset() is None:
        parser.error("--cutoff must include a UTC offset")
    if not os.environ.get("DATABASE_URL"):
        parser.error("set DATABASE_URL to a PostgreSQL evaluation snapshot")
    require_neon_optin()
    settings = Settings(
        DATABASE_URL=os.environ["DATABASE_URL"],
        EMBEDDING_PROVIDER="local_hash",
        EMBEDDING_MODEL="local-hash-v1",
        EMBEDDING_DIMENSIONS=64,
        RERANKER_PROVIDER="none",
        ANSWER_GENERATOR="extractive",
        ANSWER_TOP_K=8,
        MIN_RERANK_SCORE=0,
        MIN_EVIDENCE_CHUNKS=2,
        MIN_RETRIEVAL_SCORE=0.2,
        NEIGHBOR_EXPANSION_WINDOW=1,
    )
    if not settings.database_url.startswith("postgresql+psycopg://"):
        parser.error("expected PostgreSQL")
    questions = [
        q for path in args.dataset for q in load_jsonl_dataset(path) if q.split == "development"
    ]
    cutoff = (args.cutoff - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)
    with Session(create_db_engine(settings.database_url)) as session:
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        context = WorkflowContext(
            session, settings, ExtractiveAnswerGenerator(), CitationVerifier()
        )
        export(context, questions, cutoff, args.output_dir)


if __name__ == "__main__":
    main()
