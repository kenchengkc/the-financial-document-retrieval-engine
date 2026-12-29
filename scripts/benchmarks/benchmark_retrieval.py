"""Before/after retrieval benchmark for the multi-query / fusion upgrades.

Runs the labeled query set in ``data/evals/retrieval_benchmark.jsonl`` through a
"baseline" retriever (single query, weighted fusion, ts_rank) and the shipped
default (multi-query expansion, weighted fusion, ts_rank) and prints recall@k,
MRR and nDCG@k for each. Both rankings and expanded contexts use the same
reviewed evidence labels and exclude abstention questions.

    PYTHONPATH=src:. python3.11 -m scripts.benchmarks.benchmark_retrieval
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from statistics import mean

from sqlalchemy.orm import Session

from apps.api.app.config import get_settings
from apps.api.app.db import create_db_engine
from fdre.evals.datasets import EvalQuestion, load_jsonl_dataset
from fdre.evals.evidence import evidence_labels
from fdre.evals.metrics import recall_at_k
from fdre.evals.runner import REPORT_VERSION, VariantMetrics, evaluate_variants
from fdre.indexing.embeddings import embedding_provider_from_settings
from fdre.retrieval.dense import DenseRetriever
from fdre.retrieval.hybrid import HybridRetriever
from fdre.retrieval.neighbors import expand_with_neighbors
from fdre.retrieval.preprocess import CompanyReference, load_company_references, preprocess_query
from fdre.retrieval.query import RetrievalCandidate, SearchFilters
from fdre.retrieval.sparse import SparseRetriever
from scripts.benchmarks.eval_guard import require_neon_optin

DEFAULT_DATASET = "data/evals/retrieval_benchmark.jsonl"


def _make_retriever(
    session: Session,
    companies: list[CompanyReference],
    hybrid: HybridRetriever,
    *,
    multi_query: bool,
    k: int,
    expanded_recalls: list[float] | None = None,
) -> Callable[[EvalQuestion], list[RetrievalCandidate]]:
    def retrieve(question: EvalQuestion) -> list[RetrievalCandidate]:
        pre = preprocess_query(
            question.question,
            companies=companies,
            filters=SearchFilters(
                tickers=question.expected_tickers,
                sections=question.expected_sections,
            ),
        )
        queries = pre.rewritten_queries[1:] if multi_query else None
        hits = hybrid.search(
            session, question.question, filters=pre.filters, limit=k, queries=queries
        )
        # Compare the same hits with and without adjacent passages.
        if expanded_recalls is not None and not question.should_abstain:
            evidence = expand_with_neighbors(session, hits)
            ranked, relevant = evidence_labels(question, evidence)
            expanded_recalls.append(recall_at_k(ranked, relevant, len(ranked)))
        return hits

    return retrieve


def _scores(metric: VariantMetrics) -> tuple[float, float, float]:
    if metric.recall_at_k is None or metric.mrr is None or metric.ndcg_at_k is None:
        raise ValueError("retrieval comparison requires answerable questions")
    return metric.recall_at_k, metric.mrr, metric.ndcg_at_k


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--k", type=int, default=5)
    args = parser.parse_args()
    require_neon_optin()

    questions = load_jsonl_dataset(args.dataset)
    if not any(not q.should_abstain for q in questions):
        parser.error("retrieval comparison requires answerable questions")
    settings = get_settings()
    dense = DenseRetriever(embedding_provider_from_settings(settings))
    hybrid = HybridRetriever(dense, SparseRetriever())  # shipped defaults

    expanded_recalls: list[float] = []
    engine = create_db_engine()
    with Session(engine) as session:
        companies = load_company_references(session)
        metrics = evaluate_variants(
            questions,
            {
                "Baseline (single query)": _make_retriever(
                    session, companies, hybrid, multi_query=False, k=args.k
                ),
                "Shipped (multi-query expansion)": _make_retriever(
                    session,
                    companies,
                    hybrid,
                    multi_query=True,
                    k=args.k,
                    expanded_recalls=expanded_recalls,
                ),
            },
            k=args.k,
        )

    print(
        f"\n{REPORT_VERSION} | {metrics[0].answerable_question_count}/{len(questions)} "
        f"answerable | supplied ticker and section filters | k={args.k}\n"
    )
    print(f"{'variant':<34} {'recall':>7} {'MRR':>7} {'nDCG':>7}")
    print("-" * 58)
    base, ship = map(_scores, metrics)
    for metric, scores in zip(metrics, (base, ship), strict=True):
        print(f"{metric.variant:<34} " + " ".join(f"{v:>7.3f}" for v in scores))
    print(
        f"\nlift: recall {ship[0] - base[0]:+.3f}  "
        f"MRR {ship[1] - base[1]:+.3f}  nDCG {ship[2] - base[2]:+.3f}"
    )

    no_neighbors = ship[0]
    window_1 = mean(expanded_recalls)
    print("\ncontext recall (relevant passage reaches the generator):")
    print(f"  top-{args.k} hits only:               {no_neighbors:.3f}")
    print(f"  + neighbor expansion (window=1):   {window_1:.3f}  ({window_1 - no_neighbors:+.3f})")


if __name__ == "__main__":
    main()
