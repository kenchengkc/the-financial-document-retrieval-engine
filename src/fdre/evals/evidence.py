from __future__ import annotations

from fdre.evals.datasets import (
    EvalQuestion,
    EvidenceReference,
    evidence_fingerprint,
    normalize_evidence_text,
)
from fdre.retrieval.query import RetrievalCandidate


def evidence_labels(
    question: EvalQuestion,
    candidates: list[RetrievalCandidate],
) -> tuple[list[str | int], set[str | int]]:
    if not question.relevant_evidence:
        return (
            [candidate.chunk_id for candidate in candidates],
            set(question.relevant_chunk_ids),
        )
    ranked: list[str | int] = [
        _candidate_reference_label(candidate, question.relevant_evidence)
        for candidate in candidates
    ]
    return ranked, {reference_label(reference) for reference in question.relevant_evidence}


def _candidate_reference_label(
    candidate: RetrievalCandidate,
    relevant: list[EvidenceReference],
) -> str:
    accession = str(candidate.metadata.get("accession_number") or "")
    section = normalize_evidence_text(str(candidate.metadata.get("section") or ""))
    candidate_text = normalize_evidence_text(candidate.text)
    for reference in relevant:
        reference_section = normalize_evidence_text(reference.section or "")
        # Missing section metadata on either side still allows a filing and quote match.
        section_ok = not reference_section or not section or section == reference_section
        if (
            accession == reference.accession_number
            and section_ok
            and reference.normalized_quote in candidate_text
        ):
            return reference_label(reference)
    return f"unmatched:{candidate.chunk_id}:{evidence_fingerprint(candidate_text)}"


def reference_label(reference: EvidenceReference) -> str:
    return (
        f"{reference.accession_number}:"
        f"{normalize_evidence_text(reference.section or '')}:"
        f"{reference.content_fingerprint}"
    )
