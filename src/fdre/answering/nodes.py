from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from apps.api.app.config import Settings
from fdre.citations.verifier import AnswerClaim, CitationVerifier
from fdre.indexing.embeddings import embedding_provider_from_settings
from fdre.research.financial_facts import query_financial_facts
from fdre.retrieval.dense import DenseRetriever
from fdre.retrieval.hybrid import HybridRetriever
from fdre.retrieval.neighbors import expand_with_neighbors
from fdre.retrieval.preprocess import preprocess_answer_query
from fdre.retrieval.query import RetrievalCandidate, SearchFilters
from fdre.retrieval.rerank import reranker_from_settings
from fdre.retrieval.sparse import SparseRetriever

from .extractive import select_sentences
from .financial_requirements import REQUIRES_FINANCIAL_FACTS_PATTERN, FinancialFactRequirements
from .relevance import Decision, RelevanceCheck
from .state import AnswerWorkflowState

PRIVATE_INFORMATION_PATTERN = re.compile(
    r"\b(?:private|non-public|inside information|insider|confidential)\b",
    re.I,
)
UNSUPPORTED_FORECAST_PATTERN = re.compile(
    # explicit forecast verbs near a security price or return
    r"\b(?:predict|forecast|guarantee|price target)\b"
    r".{0,40}\b(?:stock|share price|closing price|trading range|investment return|market return)\b"
    # future-tense price questions: "what will <co>'s stock price be ..."
    r"|\bwill\b.{0,40}\b(?:stock|share)\s+price\b"
    # a security price tied to a forward period, in either order
    r"|\b(?:stock|share)\s+price\b.{0,30}\bnext\s+(?:quarter|year|month|week|day|few)\b"
    r"|\bnext\s+(?:quarter|year|month|week|day|few)\b.{0,30}\b(?:stock|share)\s+price\b"
    r"|\bfuture\b.{0,25}\b(?:stock|share)\s+price\b"
    # trading recommendations
    r"|\b(?:buy|sell|short)\s+(?:the\s+)?(?:stock|shares)\b"
    r"|\bshould\s+(?:I|we)\s+(?:buy|sell|short)\s+\$?(?-i:[A-Z]{1,5})\b",
    re.I,
)


class GeneratedAnswer(BaseModel):
    answer_text: str
    claims: list[AnswerClaim] = Field(default_factory=list)
    confidence: float
    abstention_reason: str | None = Field(default=None, exclude=True)


class AnswerGenerator(Protocol):
    def generate(
        self,
        question: str,
        evidence: list[RetrievalCandidate],
    ) -> GeneratedAnswer: ...


class ExtractiveAnswerGenerator:
    """Produce deterministic extractive claims from retrieved evidence."""

    def generate(
        self,
        question: str,
        evidence: list[RetrievalCandidate],
    ) -> GeneratedAnswer:
        narrative = [
            candidate
            for candidate in evidence
            if candidate.metadata.get("element_type") not in {"section_header", "title"}
            and candidate.metadata.get("element_type") != "table"
            and len(candidate.text.split()) >= 5
        ]
        substantive = [
            candidate
            for candidate in evidence
            if candidate.metadata.get("element_type") not in {"section_header", "title"}
            and len(candidate.text.split()) >= 5
        ]
        selection_limit = 2 if REQUIRES_FINANCIAL_FACTS_PATTERN.search(question) else 1
        answer_pool = narrative or substantive or evidence
        selected = select_sentences(question, answer_pool, selection_limit)
        claims = [
            AnswerClaim(
                claim_text=sentence,
                citation_chunk_ids=[candidate.chunk_id],
                citation_text=candidate.text,
            )
            for candidate, sentence in selected
        ]
        return GeneratedAnswer(
            answer_text=" ".join(claim.claim_text for claim in claims),
            claims=claims,
            confidence=sum(_candidate_score(candidate) for candidate, _ in selected)
            / max(len(selected), 1),
        )


@dataclass(slots=True)
class WorkflowContext:
    session: Session
    settings: Settings
    generator: AnswerGenerator
    verifier: CitationVerifier
    relevance: RelevanceCheck | None = None

    @property
    def retriever(self) -> HybridRetriever:
        provider = embedding_provider_from_settings(self.settings)
        return HybridRetriever(
            DenseRetriever(provider), SparseRetriever(bm25=True), deduplicate_headings=True
        )


def preprocess_query_node(
    context: WorkflowContext,
    state: AnswerWorkflowState,
) -> AnswerWorkflowState:
    result = preprocess_answer_query(context.session, state["user_query"])
    filters = result.filters.model_dump(mode="json")
    return {
        "rewritten_queries": result.rewritten_queries,
        "filters": filters,
        "route": list(result.routes),
        "trace": _trace(state, "preprocess_query", {"filters": filters}),
    }


def route_tools_node(context: WorkflowContext, state: AnswerWorkflowState) -> AnswerWorkflowState:
    del context
    routes = state.get("route", ["text"])
    return {
        "route": routes,
        "trace": _trace(state, "route_tools", {"routes": routes}),
    }


def retrieve_text_node(context: WorkflowContext, state: AnswerWorkflowState) -> AnswerWorkflowState:
    filters = SearchFilters.model_validate(state.get("filters", {}))
    candidates = context.retriever.search(
        context.session,
        state["rewritten_queries"][0],
        filters=filters,
        limit=max(context.settings.answer_top_k, 10),
        queries=state["rewritten_queries"][1:],
    )
    return {
        "text_candidates": [candidate.model_dump(mode="json") for candidate in candidates],
        "trace": _trace(state, "retrieve_text", {"count": len(candidates)}),
    }


def retrieve_tables_node(
    context: WorkflowContext,
    state: AnswerWorkflowState,
) -> AnswerWorkflowState:
    if "tables" not in state.get("route", []):
        return {
            "table_candidates": [],
            "trace": _trace(state, "retrieve_tables", {"count": 0, "skipped": True}),
        }
    base_filters = SearchFilters.model_validate(state.get("filters", {}))
    existing_tables = [
        payload
        for payload in state.get("text_candidates", [])
        if payload.get("metadata", {}).get("element_type") == "table"
    ]
    # Reuse is safe only when the first retrieval was already table-only. A general
    # candidate pool can contain one incidental table while omitting the relevant
    # table; treating that single hit as complete used to suppress the dedicated
    # table search and caused candidate-generation loss on table-routed questions.
    table_only = set(base_filters.element_types) == {"table"}
    if existing_tables and table_only:
        return {
            "table_candidates": existing_tables,
            "trace": _trace(
                state,
                "retrieve_tables",
                {"count": len(existing_tables), "reused": True},
            ),
        }
    filters = base_filters.model_copy(update={"element_types": ["table"]})
    candidates = context.retriever.search(
        context.session,
        state["rewritten_queries"][0],
        filters=filters,
        limit=max(context.settings.answer_top_k, 10),
        queries=state["rewritten_queries"][1:],
    )
    return {
        "table_candidates": [candidate.model_dump(mode="json") for candidate in candidates],
        "trace": _trace(
            state,
            "retrieve_tables",
            {"count": len(candidates), "reused": False},
        ),
    }


def retrieve_financial_facts_node(
    context: WorkflowContext,
    state: AnswerWorkflowState,
    request: FinancialFactRequirements | None = None,
) -> AnswerWorkflowState:
    request = request or FinancialFactRequirements.for_state(state)
    if request is None or request.skip_reason:
        details: dict[str, Any] = {"count": 0, "skipped": True}
        if request is not None:
            details["reason"] = request.skip_reason
        return {
            "financial_facts": [],
            "trace": _trace(state, "retrieve_financial_facts", details),
        }
    result = query_financial_facts(context.session, request.query)
    serialized = [fact.model_dump(mode="json") for fact in result.facts]
    return {
        "financial_facts": serialized,
        "trace": _trace(state, "retrieve_financial_facts", {"count": len(serialized)}),
    }


def merge_candidates_node(
    context: WorkflowContext,
    state: AnswerWorkflowState,
) -> AnswerWorkflowState:
    del context
    merged: dict[int, RetrievalCandidate] = {}
    for payload in [
        *state.get("text_candidates", []),
        *state.get("table_candidates", []),
    ]:
        candidate = RetrievalCandidate.model_validate(payload)
        existing = merged.get(candidate.chunk_id)
        if existing is None or _candidate_score(candidate) > _candidate_score(existing):
            merged[candidate.chunk_id] = candidate
    candidates = sorted(
        merged.values(),
        key=lambda candidate: (-_candidate_score(candidate), candidate.chunk_id),
    )
    return {
        "retrieved_candidates": [
            candidate.model_dump(mode="json") for candidate in candidates
        ],
        "trace": _trace(state, "merge_candidates", {"count": len(candidates)}),
    }


def rerank_node(context: WorkflowContext, state: AnswerWorkflowState) -> AnswerWorkflowState:
    candidates = [
        RetrievalCandidate.model_validate(payload)
        for payload in state.get("retrieved_candidates", [])
    ]
    reranked = reranker_from_settings(context.settings).rerank(
        state["user_query"],
        candidates,
        top_n=context.settings.answer_top_k,
    )
    floor = context.settings.min_rerank_score
    if floor > 0:
        reranked = [
            candidate for candidate in reranked if (candidate.rerank_score or 0.0) >= floor
        ]
    return {
        "reranked_candidates": [
            candidate.model_dump(mode="json") for candidate in reranked
        ],
        "trace": _trace(state, "rerank", {"count": len(reranked)}),
    }


def evaluate_retrieval_gate_node(
    context: WorkflowContext,
    state: AnswerWorkflowState,
    request: FinancialFactRequirements | None = None,
) -> AnswerWorkflowState:
    candidates = [
        RetrievalCandidate.model_validate(payload)
        for payload in state.get("reranked_candidates", [])
    ]
    maximum = max((_candidate_score(candidate) for candidate in candidates), default=0.0)
    reason: str | None = None
    if PRIVATE_INFORMATION_PATTERN.search(state["user_query"]):
        reason = "The question asks for unavailable or non-public information."
    elif UNSUPPORTED_FORECAST_PATTERN.search(state["user_query"]):
        reason = "FDRE does not forecast securities prices or provide trading recommendations."
    else:
        request = request or FinancialFactRequirements.for_state(state)
        if request is not None:
            reason = request.abstention_reason(state.get("financial_facts", []))
    if reason is None:
        if len(candidates) < context.settings.min_evidence_chunks:
            reason = "Insufficient retrieved evidence."
        elif maximum < context.settings.min_retrieval_score:
            reason = (
                "No passage matched your question closely enough. "
                "Try adding a company name and reporting period."
            )
    evidence_candidates = candidates
    if reason is None and context.settings.neighbor_expansion_window > 0:
        # Enrich the passing hits with adjacent passages for generation; the gate
        # decision above is unchanged (it ran on the ranked hits only).
        evidence_candidates = expand_with_neighbors(
            context.session,
            candidates,
            window=context.settings.neighbor_expansion_window,
            filters=SearchFilters.model_validate(state.get("filters", {})),
        )
    return {
        "retrieval_gate": {
            "evidence_count": len(candidates),
            "max_score": maximum,
            "passed": reason is None,
        },
        "evidence": [candidate.model_dump(mode="json") for candidate in evidence_candidates],
        "should_abstain": reason is not None,
        "abstention_reason": reason,
        "trace": _trace(
            state,
            "evaluate_retrieval_gate",
            {"passed": reason is None, "reason": reason},
        ),
    }


def generate_answer_node(
    context: WorkflowContext,
    state: AnswerWorkflowState,
) -> AnswerWorkflowState:
    if state.get("should_abstain"):
        return {"trace": _trace(state, "generate_answer", {"skipped": True})}
    evidence = [
        RetrievalCandidate.model_validate(payload) for payload in state.get("evidence", [])
    ]
    answer = context.generator.generate(state["user_query"], evidence)
    if answer.abstention_reason is not None:
        return {
            "answer": None,
            "should_abstain": True,
            "abstention_reason": answer.abstention_reason,
            "trace": _trace(state, "generate_answer", {"claim_count": 0}),
        }
    return {
        "answer": answer.model_dump(mode="json"),
        "trace": _trace(state, "generate_answer", {"claim_count": len(answer.claims)}),
    }


def verify_citations_node(
    context: WorkflowContext,
    state: AnswerWorkflowState,
) -> AnswerWorkflowState:
    if state.get("should_abstain") or not state.get("answer"):
        return {"trace": _trace(state, "verify_citations", {"skipped": True})}
    answer = GeneratedAnswer.model_validate(state["answer"])
    evidence = [
        RetrievalCandidate.model_validate(payload) for payload in state.get("evidence", [])
    ]
    verification = context.verifier.verify(answer.claims, evidence)
    return {
        "citations": [
            citation.model_dump(mode="json") for citation in verification.citations
        ],
        "errors": [*state.get("errors", []), *verification.errors],
        "should_abstain": not verification.valid,
        "abstention_reason": (
            None if verification.valid else "Citation verification failed."
        ),
        "trace": _trace(
            state,
            "verify_citations",
            {"valid": verification.valid, "errors": verification.errors},
        ),
    }


def check_relevance_node(check: RelevanceCheck, state: AnswerWorkflowState) -> AnswerWorkflowState:
    answer = state["answer"]
    if answer is None:
        raise ValueError("relevance check requires a verified answer")
    verdict = check(state["user_query"], answer["answer_text"])
    result: AnswerWorkflowState = {
        "relevance_check": verdict.value,
        "trace": _trace(state, "check_relevance", {"decision": verdict.value}),
    }
    if verdict is not Decision.PASS:
        result["should_abstain"] = True
        result["abstention_reason"] = "The answer did not resolve the requested fact."
    return result


def finalize_or_abstain_node(
    context: WorkflowContext,
    state: AnswerWorkflowState,
) -> AnswerWorkflowState:
    del context
    if state.get("should_abstain"):
        return {
            "answer": None,
            "citations": [],
            "trace": _trace(
                state,
                "finalize_or_abstain",
                {"abstained": True, "reason": state.get("abstention_reason")},
            ),
        }
    return {
        "trace": _trace(state, "finalize_or_abstain", {"abstained": False})
    }


def _candidate_score(candidate: RetrievalCandidate) -> float:
    if candidate.rerank_score is not None:
        return candidate.rerank_score
    return candidate.hybrid_score or 0.0


def _trace(
    state: AnswerWorkflowState,
    node: str,
    details: dict[str, Any],
) -> list[dict[str, Any]]:
    return [*state.get("trace", []), {"node": node, "details": details}]
