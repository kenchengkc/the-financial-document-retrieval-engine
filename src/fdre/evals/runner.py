from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import mean, median
from typing import Any

from fdre.evals.datasets import EvalQuestion, EvidenceReference
from fdre.evals.evidence import evidence_labels, reference_label
from fdre.evals.metrics import (
    binary_precision_recall_f1,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)
from fdre.retrieval.query import RetrievalCandidate

REPORT_VERSION = "fdre-retrieval-eval-v2"


@dataclass(frozen=True, slots=True)
class EvaluationOutcome:
    """Leave unobserved answer decisions and entity predictions unset."""

    candidates: list[RetrievalCandidate]
    latency_ms: float = 0.0
    provider_cost_usd: float = 0.0
    abstained: bool | None = None
    citations: tuple[EvidenceReference, ...] = ()
    inferred_tickers: tuple[str, ...] | None = None


RetrieverVariant = Callable[
    [EvalQuestion],
    list[RetrievalCandidate] | EvaluationOutcome,
]


@dataclass(frozen=True, slots=True)
class VariantMetrics:
    variant: str
    recall_at_k: float | None
    precision_at_k: float | None
    mrr: float | None
    ndcg_at_k: float | None
    section_hit_rate: float | None
    ticker_filter_accuracy: float | None
    table_recall_at_k: float | None
    citation_precision: float | None
    abstention_precision: float | None
    abstention_recall: float | None
    abstention_macro_f1: float | None
    entity_resolution_accuracy: float | None
    latency_p50_ms: float
    latency_p95_ms: float
    average_provider_cost_usd: float
    question_count: int
    answerable_question_count: int
    abstention_question_count: int
    table_question_count: int
    section_question_count: int
    ticker_question_count: int
    empty_result_count: int
    citation_count: int


def evaluate_variants(
    questions: list[EvalQuestion],
    variants: dict[str, RetrieverVariant],
    *,
    k: int = 5,
) -> list[VariantMetrics]:
    return evaluate_variants_at_ks(questions, variants, ks=(k,))[k]


def write_eval_report(
    output_dir: str | Path,
    metrics: list[VariantMetrics],
    *,
    k: int,
    benchmark_metadata: dict[str, Any] | None = None,
) -> tuple[Path, Path]:
    return _write_report(output_dir, {k: metrics}, benchmark_metadata, single=True)


def write_multi_k_eval_report(
    output_dir: str | Path,
    metrics_by_k: dict[int, list[VariantMetrics]],
    *,
    benchmark_metadata: dict[str, Any] | None = None,
) -> tuple[Path, Path]:
    """Write one report for a ranking evaluated at multiple K cutoffs."""
    return _write_report(output_dir, metrics_by_k, benchmark_metadata, single=False)


def _score(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def _write_report(
    output_dir: str | Path,
    metrics_by_k: dict[int, list[VariantMetrics]],
    metadata: dict[str, Any] | None,
    *,
    single: bool,
) -> tuple[Path, Path]:
    if not metrics_by_k:
        raise ValueError("metrics_by_k must not be empty")
    ks = sorted(metrics_by_k)
    by_k = {k: {m.variant: m for m in metrics_by_k[k]} for k in ks}
    if any(len(by_k[k]) != len(metrics_by_k[k]) for k in ks):
        raise ValueError("duplicate variant names at the same K cutoff")
    first = by_k[ks[0]]
    if not first or any(row.keys() != first.keys() for row in by_k.values()):
        raise ValueError("all K cutoffs must contain the same variants")
    counts = {
        (
            m.question_count,
            m.answerable_question_count,
            m.abstention_question_count,
            m.table_question_count,
            m.section_question_count,
            m.ticker_question_count,
        )
        for row in by_k.values()
        for m in row.values()
    }
    if len(counts) != 1:
        raise ValueError("all variants and K cutoffs must have the same question counts")
    sample = next(iter(first.values()))
    if metadata and metadata.get("question_count", sample.question_count) != sample.question_count:
        raise ValueError("benchmark question_count does not match metrics")

    # Preserve the existing single-K list and multi-K mapping formats.
    records = {str(k): [asdict(m) for m in metrics_by_k[k]] for k in ks}
    payload: dict[str, Any] = {"schema_version": REPORT_VERSION, "benchmark": metadata or {}}
    if single:
        payload.update(k=ks[0], metrics=records[str(ks[0])])
    else:
        payload.update(ks=ks, metrics=records)

    lines = [
        f"# Retrieval evaluation ({REPORT_VERSION})",
        "",
        f"Of {sample.question_count} queries, {sample.answerable_question_count} answerable "
        f"queries count toward ranking and {sample.abstention_question_count} require abstention.",
        f"The table subset includes {sample.table_question_count} answerable queries with "
        "table category or answer type. Time and cost include every query.",
        "Missing predictions and undefined metrics are shown as n/a.",
        "",
    ]
    if metadata and metadata.get("query_scope"):
        lines.extend([f"Query scope is `{metadata['query_scope']}`.", ""])
    headers = [
        *(f"Recall@{k}" for k in ks),
        "MRR",
        *(f"nDCG@{k}" for k in ks),
        *(f"Table Recall@{k}" for k in ks),
        "Empty results",
        "Citation precision",
        "Abstention macro F1",
        "Entity accuracy",
        "p95 ms",
        "Cost/query",
    ]
    lines.append("| Variant | " + " | ".join(headers) + " |")
    lines.append("| --- |" + " ---: |" * len(headers))
    for name, shared in first.items():
        metrics = [by_k[k][name] for k in ks]
        values = [
            *(_score(m.recall_at_k) for m in metrics),
            _score(shared.mrr),
            *(_score(m.ndcg_at_k) for m in metrics),
            *(_score(m.table_recall_at_k) for m in metrics),
            str(shared.empty_result_count),
            _score(shared.citation_precision),
            _score(shared.abstention_macro_f1),
            _score(shared.entity_resolution_accuracy),
            f"{shared.latency_p95_ms:.1f}",
            f"${shared.average_provider_cost_usd:.6f}",
        ]
        lines.append(f"| {name} | " + " | ".join(values) + " |")

    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    json_path = directory / "retrieval_eval.json"
    markdown_path = directory / "retrieval_eval.md"
    json_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    markdown_path.write_text("\n".join(lines) + "\n")
    return json_path, markdown_path


def evaluate_variants_at_ks(
    questions: list[EvalQuestion],
    variants: dict[str, RetrieverVariant],
    *,
    ks: tuple[int, ...] = (5, 10, 20),
) -> dict[int, list[VariantMetrics]]:
    """Evaluate retriever variants at multiple K cutoffs.

    Each query is retrieved **once** per variant.  The same ranked result
    list is then scored at every requested K.

    Ranking metrics require labels and exclude abstention cases. Time, cost,
    and empty results cover all questions. An unobserved or undefined metric
    is None. Supply explicit decisions on every row to score abstention.

    Returns ``{k: [VariantMetrics, ...]}`` — one ``VariantMetrics`` per
    variant at each K.
    """
    if not ks:
        raise ValueError("ks must not be empty")
    if any(k <= 0 for k in ks):
        raise ValueError("ks must contain positive integers")
    ks = tuple(sorted(set(ks)))

    if not questions:
        raise ValueError("questions must not be empty")
    for question in questions:
        if question.should_abstain:
            continue
        if not question.relevant_evidence and not question.relevant_chunk_ids:
            raise ValueError(f"{question.question_id}: no relevant evidence for retrieval")

    results: dict[int, list[VariantMetrics]] = {k: [] for k in ks}
    for name, retrieve in variants.items():
        per_k = _evaluate_variant_at_ks(name, questions, retrieve, ks=ks)
        for k in ks:
            results[k].append(per_k[k])
    return results


def _evaluate_variant_at_ks(
    name: str,
    questions: list[EvalQuestion],
    retrieve: RetrieverVariant,
    *,
    ks: tuple[int, ...],
) -> dict[int, VariantMetrics]:

    # Per-K accumulators
    recalls: dict[int, list[float]] = {k: [] for k in ks}
    precisions: dict[int, list[float]] = {k: [] for k in ks}
    ndcgs: dict[int, list[float]] = {k: [] for k in ks}
    section_hits: dict[int, list[float]] = {k: [] for k in ks}
    ticker_hits: dict[int, list[float]] = {k: [] for k in ks}
    table_recalls: dict[int, list[float]] = {k: [] for k in ks}

    # K-independent accumulators
    reciprocal_ranks: list[float] = []
    correct_citations = citation_count = empty_results = 0
    abstention_expected: list[bool] = []
    abstention_predicted: list[bool] = []
    entity_hits: list[float] = []
    latencies: list[float] = []
    provider_costs: list[float] = []

    for question in questions:
        retrieved = retrieve(question)
        outcome = (
            retrieved
            if isinstance(retrieved, EvaluationOutcome)
            else EvaluationOutcome(candidates=retrieved)
        )
        candidates = outcome.candidates
        latencies.append(outcome.latency_ms)
        provider_costs.append(outcome.provider_cost_usd)
        empty_results += int(not candidates)

        if outcome.abstained is not None:
            abstention_expected.append(question.should_abstain)
            abstention_predicted.append(outcome.abstained)
        if outcome.inferred_tickers is not None:
            entity_hits.append(
                float(set(outcome.inferred_tickers) == set(question.expected_tickers))
            )
        if outcome.citations:
            expected = {reference_label(ref) for ref in question.relevant_evidence}
            returned = {reference_label(ref) for ref in outcome.citations}
            correct_citations += len(returned & expected)
            citation_count += len(returned)

        if question.should_abstain:
            continue

        ranked_ids, relevant_ids = evidence_labels(question, candidates)
        reciprocal_ranks.append(reciprocal_rank(ranked_ids, relevant_ids))
        for k in ks:
            recall = recall_at_k(ranked_ids, relevant_ids, k)
            recalls[k].append(recall)
            precisions[k].append(precision_at_k(ranked_ids, relevant_ids, k))
            ndcgs[k].append(ndcg_at_k(ranked_ids, relevant_ids, k))
            if question.category == "table" or question.answer_type == "table":
                table_recalls[k].append(recall)
            if question.expected_sections:
                sections = (c.metadata.get("section") for c in candidates[:k])
                section_hits[k].append(
                    float(any(s in question.expected_sections for s in sections))
                )
            if question.expected_tickers:
                tickers = (c.metadata.get("ticker") for c in candidates[:k])
                ticker_hits[k].append(float(any(t in question.expected_tickers for t in tickers)))

    count = len(questions)
    answerable = len(reciprocal_ranks)
    # A variant must report decisions for the whole set, including failures.
    abstention_precision = abstention_recall = abstention_f1 = None
    if len(abstention_predicted) == count:
        precision, recall, macro_f1 = binary_precision_recall_f1(
            abstention_expected, abstention_predicted
        )
        abstention_precision = precision if any(abstention_predicted) else None
        abstention_recall = recall if any(abstention_expected) else None
        abstention_f1 = macro_f1 if 0 < answerable < count else None

    mrr = _mean(reciprocal_ranks)
    entity_acc = mean(entity_hits) if len(entity_hits) == count else None
    lat_p50 = median(latencies)
    lat_p95 = _percentile(latencies, 0.95)
    avg_cost = mean(provider_costs)

    return {
        k: VariantMetrics(
            variant=name,
            recall_at_k=_mean(recalls[k]),
            precision_at_k=_mean(precisions[k]),
            mrr=mrr,
            ndcg_at_k=_mean(ndcgs[k]),
            section_hit_rate=_mean(section_hits[k]),
            ticker_filter_accuracy=_mean(ticker_hits[k]),
            table_recall_at_k=_mean(table_recalls[k]),
            citation_precision=correct_citations / citation_count if citation_count else None,
            abstention_precision=abstention_precision,
            abstention_recall=abstention_recall,
            abstention_macro_f1=abstention_f1,
            entity_resolution_accuracy=entity_acc,
            latency_p50_ms=lat_p50,
            latency_p95_ms=lat_p95,
            average_provider_cost_usd=avg_cost,
            question_count=count,
            answerable_question_count=answerable,
            abstention_question_count=count - answerable,
            table_question_count=len(table_recalls[k]),
            section_question_count=len(section_hits[k]),
            ticker_question_count=len(ticker_hits[k]),
            empty_result_count=empty_results,
            citation_count=citation_count,
        )
        for k in ks
    }


def _mean(values: list[float]) -> float | None:
    return mean(values) if values else None


def _percentile(values: list[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(math.ceil(quantile * len(ordered)) - 1)))
    return ordered[index]
