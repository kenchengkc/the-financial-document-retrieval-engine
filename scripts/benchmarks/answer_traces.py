"""Export development or pinned holdout answer traces for Revision Index."""

from __future__ import annotations

import argparse
import json
import os
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from apps.api.app.config import Settings
from apps.api.app.db import create_db_engine
from apps.api.app.models import Embedding
from fdre.answering.local_qnli import local_relevance
from fdre.answering.nodes import AnswerGenerator, ExtractiveAnswerGenerator, WorkflowContext
from fdre.citations.verifier import CitationVerifier
from fdre.evals.answer_snapshot import write_snapshot
from fdre.evals.answer_trace import (
    claim_contains_reference,
    reference_scope,
    review_row,
    trace_answer,
)
from fdre.evals.datasets import EvalQuestion, load_jsonl_dataset
from fdre.evals.filing_reader import FilingReader, load_gguf, load_mlx
from fdre.evals.local_nli import local_predictor
from scripts.benchmarks.eval_guard import require_neon_optin


def export(
    context: WorkflowContext,
    questions: list[EvalQuestion],
    cutoff: int,
    destination: Path,
    *,
    review: bool = False,
    holdout_sha256: str | None = None,
) -> None:
    """Publish only complete runs, after reading every trace back from the local store."""
    import mlflow

    if not questions:
        raise ValueError("no evaluation questions")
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
        out.mkdir(mode=0o700)
        with (
            (out / "corpus.jsonl").open("x", encoding="utf-8", newline="\n") as corpus,
            (out / "queries.jsonl").open("x", encoding="utf-8", newline="\n") as queries,
        ):
            snapshot, evaluation = write_snapshot(
                context.session,
                questions,
                cutoff,
                corpus=corpus,
                queries=queries,
                holdout_sha256=holdout_sha256,
            )
        mlflow.set_tracking_uri(f"sqlite:///{work / 'traces.db'}")
        experiment = mlflow.create_experiment("fdre", artifact_location=(work / "data").as_uri())
        mlflow.set_experiment(experiment_id=experiment)
        client = mlflow.MlflowClient()
        ids = []
        with ExitStack() as stack:
            claims = stack.enter_context((out / "claims.jsonl").open("x", encoding="utf-8"))
            scope = stack.enter_context((out / "scope.jsonl").open("x", encoding="utf-8"))
            roster = stack.enter_context((out / "queries.jsonl").open(encoding="utf-8"))
            if review:
                private_path = out / "review.jsonl"
                private_path.touch(mode=0o600, exist_ok=False)
                private = stack.enter_context(private_path.open("w", encoding="utf-8"))
            for question, line in zip(questions, roster, strict=True):
                assert question.question_id is not None
                trace_id, state = trace_answer(
                    context,
                    question.question,
                    query_id=question.question_id,
                    cutoff=cutoff,
                    snapshot=snapshot,
                    evaluation=evaluation,
                    review=review,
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
                query = json.loads(line)
                if query["query_id"] != question.question_id:
                    raise ValueError("question order changed during export")
                references = [int(ref["id"]) for ref in query["relevant"]]
                assessment = reference_scope(context.session, references, state)
                scope_row = {"query_id": question.question_id, "trace_id": trace_id, **assessment}
                scope.write(json.dumps(scope_row) + "\n")
                if review:
                    record = review_row(question.question_id, trace_id, state)
                    private.write(json.dumps(record) + "\n")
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
    parser.add_argument("--holdout-sha256", help="require exactly this frozen holdout dataset")
    models = parser.add_mutually_exclusive_group()
    models.add_argument(
        "--model-dir", type=Path, help="run a local MLX model instead of extraction"
    )
    models.add_argument("--gguf", type=Path, help="run a local GGUF chat model on CPU")
    parser.add_argument(
        "--relevance-model", type=Path, help="check each verified answer with a local QNLI snapshot"
    )
    parser.add_argument("--review", action="store_true", help="save private review text separately")
    parser.add_argument(
        "--verify-support", action="store_true", help="check generated claims with local NLI"
    )
    args = parser.parse_args()
    if args.verify_support and not (args.model_dir or args.gguf):
        parser.error("--verify-support requires --model-dir or --gguf")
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
    questions = [q for path in args.dataset for q in load_jsonl_dataset(path)]
    if args.holdout_sha256 is None:
        questions = [q for q in questions if q.split == "development"]
    reader: AnswerGenerator = ExtractiveAnswerGenerator()
    if args.model_dir or args.gguf:
        reader = FilingReader(
            load_gguf(args.gguf) if args.gguf else load_mlx(args.model_dir),
            predict=local_predictor() if args.verify_support else None,
        )
    relevance = local_relevance(args.relevance_model) if args.relevance_model else None
    cutoff = (args.cutoff - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)
    with Session(create_db_engine(settings.database_url)) as session:
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        context = WorkflowContext(session, settings, reader, CitationVerifier(), relevance)
        export(
            context,
            questions,
            cutoff,
            args.output_dir,
            review=args.review,
            holdout_sha256=args.holdout_sha256,
        )


if __name__ == "__main__":
    main()
