"""Trace a single answer workflow without including filing text in MLflow."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.app.models import Chunk, Company, Document
from fdre.answering.nodes import WorkflowContext
from fdre.answering.state import AnswerWorkflowState
from fdre.answering.workflow import run_answer_workflow
from fdre.evals.datasets import EvalQuestion, evidence_reference_matches
from fdre.retrieval.query import SearchFilters
from fdre.retrieval.scope import apply_filing_filters


def reference_scope(
    session: Session, references: list[int], state: AnswerWorkflowState
) -> dict[str, Any]:
    """Explain a search miss against the snapshot's labeled chunks after the trace closes."""
    if not references:
        return {"status": "no_reference", "excluded_by": {}}
    filters = SearchFilters.model_validate(state["filters"])
    # A dedicated table search can admit tables alongside the text route's element types.
    if filters.element_types and "tables" in state.get("route", []):
        filters.element_types = [*filters.element_types, "table"]
    excluded: dict[str, list[str]] = {str(key): [] for key in references}
    statement = select(Chunk.id).where(Chunk.id.in_(references))
    # Filing filters are conjunctive. Check them independently to find every blocker.
    for name, value in filters.model_dump(exclude_defaults=True).items():
        single = SearchFilters.model_validate({name: value})
        admitted = set(session.scalars(apply_filing_filters(statement, single)))
        for key in references:
            if key not in admitted:
                excluded[str(key)].append(name)
    observed = {row["chunk_id"] for row in state["retrieved_candidates"]}
    if observed.intersection(references):
        status = "hit"
    elif all(excluded.values()):
        status = "filtered"
    else:
        status = "eligible_miss"
    return {"status": status, "excluded_by": excluded}


def _references(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"id": str(row["chunk_id"]), "revision": 1} for row in rows]


def _review_fields(state: AnswerWorkflowState, *, include_text: bool = False) -> dict[str, Any]:
    answer = state["answer"]
    if not answer:
        return {"claims": []}
    sources: dict[str, dict[int, None]] = {}
    for claim in answer["claims"]:
        sources.setdefault(claim["claim_text"], {}).update(
            dict.fromkeys(claim["citation_chunk_ids"])
        )
    claims = []
    for text, ids in sources.items():
        refs = [{"id": str(key), "revision": 1} for key in ids]
        claims.append(
            {
                "sha256": hashlib.sha256(text.encode()).hexdigest(),
                "citations": refs,
                **({"text": text} if include_text else {}),
            }
        )
    # One claim can occur more than once in the delivered answer.
    answer_text = answer["answer_text"]
    return {
        "claims": claims,
        "answer_sha256": hashlib.sha256(answer_text.encode()).hexdigest(),
        **({"answer_text": answer_text} if include_text else {}),
    }


def review_row(query_id: str, trace_id: str, state: AnswerWorkflowState) -> dict[str, Any]:
    """Private input to a reviewer. Never include the expected answer or passage."""
    evidence = {str(c["chunk_id"]): c for c in state["evidence"]}
    fields = _review_fields(state, include_text=True)
    for item in fields["claims"]:
        for citation in item["citations"]:
            source = evidence[citation["id"]]
            citation["text"] = source["text"]
            for key in ("ticker", "company_name", "accession_number", "filing_date", "section"):
                citation[key] = source["metadata"].get(key)
    return {
        "trace_id": trace_id,
        "query_id": query_id,
        "question": state["user_query"],
        "abstention_reason": state.get("abstention_reason"),
        **fields,
    }


def trace_answer(
    context: WorkflowContext,
    question: str,
    *,
    query_id: str,
    cutoff: int,
    snapshot: str,
    evaluation: str,
    review: bool = False,
) -> tuple[str, AnswerWorkflowState]:
    import mlflow

    inputs = {
        "query_id": query_id,
        "cutoff": cutoff,
        "snapshot": snapshot,
        "evaluation": evaluation,
    }

    @contextmanager
    def observe(name: Literal["search", "retrieve"], state: AnswerWorkflowState) -> Iterator[None]:
        with mlflow.start_span(name=name, span_type="RETRIEVER") as span:
            span.set_inputs(inputs)
            yield
            hits = state["retrieved_candidates" if name == "search" else "reranked_candidates"]
            span.set_outputs(
                [
                    {"id": ref["id"], "metadata": {"revision": ref["revision"]}, "page_content": ""}
                    for ref in _references(hits)
                ]
            )

    with mlflow.start_span(name="answer", span_type="CHAIN") as root:
        root.set_inputs(inputs)
        state = run_answer_workflow(context, question, observe=observe)
        passed = state["retrieval_gate"]["passed"]
        # The workflow retains evidence for debugging even when generation was skipped.
        root.set_outputs(
            {
                "gate_passed": passed,
                "abstained": state["should_abstain"],
                "context": _references(state["evidence"]) if passed else [],
                "citations": _references(
                    list({c["chunk_id"]: c for c in state["citations"]}.values())
                ),
                **(_review_fields(state) if review else {}),
                **(
                    {"relevance_check": state["relevance_check"]}
                    if "relevance_check" in state
                    else {}
                ),
            }
        )
    return root.trace_id, state


def claim_contains_reference(
    session: Session, question: EvalQuestion, state: AnswerWorkflowState
) -> bool:
    """Check the emitted claim itself, not a possibly much longer citation."""
    answer = state["answer"]
    if not answer:
        return False
    if answer["answer_text"] != " ".join(claim["claim_text"] for claim in answer["claims"]):
        raise ValueError("expected an answer composed of the verified claims")
    # Citations carry denormalized metadata. Check their destinations against
    # authoritative rows after the trace closes, including nonmatching citations.
    matched = False
    for citation in state["citations"]:
        key = citation["chunk_id"]
        row = session.execute(
            select(
                Document.accession_number,
                Document.primary_document_url,
                Document.source_url,
                Company.ticker,
                Company.cik,
                Chunk.section,
                Chunk.chunk_text,
            )
            .select_from(Chunk)
            .join(Document, Chunk.document_id == Document.id)
            .join(Company, Company.id == Document.company_id)
            .where(Chunk.id == key)
        ).one()
        expected = {
            "accession_number": row.accession_number,
            "ticker": row.ticker,
            "cik": row.cik,
            "source_url": row.primary_document_url or row.source_url,
        }
        metadata = citation["metadata"]
        for field, value in expected.items():
            if metadata.get(field, value) != value:
                raise ValueError(f"citation {key} has inconsistent {field}")
        matched |= any(
            all(
                evidence_reference_matches(
                    reference, accession_number=row.accession_number, section=row.section, text=text
                )
                for text in (citation["claim_text"], row.chunk_text)
            )
            for reference in question.relevant_evidence
        )
    return matched
