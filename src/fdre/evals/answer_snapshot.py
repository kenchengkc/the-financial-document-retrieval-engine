"""Independent evaluation inputs for one immutable snapshot of SEC filings."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import TextIO

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.app.models import Chunk, Company, Document, FinancialFact
from fdre.evals.datasets import (
    EvalQuestion,
    EvidenceReference,
    compute_dataset_sha256,
    evidence_reference_matches,
)
from fdre.retrieval.query import SearchFilters
from fdre.retrieval.scope import apply_filing_filters

_ACCESSION = re.compile(r"[0-9]{10}-[0-9]{2}-[0-9]{6}")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _utc(value: datetime) -> datetime:
    # SQLite strips offsets from UTC timestamps.
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def write_snapshot(
    session: Session,
    questions: Sequence[EvalQuestion],
    cutoff: int,
    *,
    corpus: TextIO,
    queries: TextIO,
    holdout_sha256: str | None = None,
) -> tuple[str, str]:
    """Write JSONL and return the corpus and evaluation SHA-256 digests.

    Each chunk is revision 1 within this snapshot only. Times are UTC Unix
    microseconds. Use UTF-8 streams with LF newlines and discard both on error.
    """
    if type(cutoff) is not int or not -(2**63) <= cutoff < 2**63:
        raise ValueError("cutoff must be a signed 64-bit integer in Unix microseconds")
    evaluation = compute_dataset_sha256(list(questions))
    if holdout_sha256 is not None and (
        not questions
        or evaluation != holdout_sha256
        or any(q.split != "holdout" for q in questions)
    ):
        raise ValueError("expected the exact pinned holdout roster")
    roster: dict[str, EvalQuestion] = {}
    references: dict[str, list[tuple[str, EvidenceReference]]] = defaultdict(list)
    for question in questions:
        if holdout_sha256 is None and question.split != "development":
            raise ValueError("holdout questions require a pinned roster")
        if question.as_of is not None:
            raise ValueError("snapshot questions cannot have as_of overrides")
        qid = question.question_id
        if not qid or qid.strip() != qid or qid in roster:
            raise ValueError("question IDs must be nonblank, trimmed and unique")
        roster[qid] = question
        if not question.should_abstain:
            for ref in question.relevant_evidence:
                if not _ACCESSION.fullmatch(ref.accession_number or ""):
                    raise ValueError(f"invalid evidence accession for {qid}")
                references[ref.accession_number].append((qid, ref))

    digest = hashlib.sha256()

    def emit(key: str, available: datetime | None, identity: object) -> None:
        if available is None:
            raise ValueError(f"missing available_at for {key}")
        micros = (_utc(available) - _EPOCH) // timedelta(microseconds=1)
        if micros > cutoff:
            raise ValueError(f"{key} was not available at the snapshot cutoff")
        row = {
            "id": key,
            "revision": 1,
            "available_at": micros,
            "fingerprint": hashlib.sha256(_canonical_json(identity).encode()).hexdigest(),
        }
        line = _canonical_json(row) + "\n"
        corpus.write(line)
        digest.update(line.encode())

    statement = select(
        Chunk.id,
        Document.id,
        Document.source_type,
        Document.accession_number,
        Document.available_at,
        Chunk.section,
        Chunk.chunk_text,
        Company.cik,
        Company.ticker,
        Document.form_type,
        Document.filing_date,
        Document.period_end_date,
        Chunk.chunk_type,
        Chunk.metadata_json,
        Company.name,
    ).select_from(Chunk)
    statement = (
        apply_filing_filters(statement, SearchFilters())
        .order_by(Chunk.id)
        .execution_options(yield_per=1000, autoflush=False)
    )
    documents: dict[str, int] = {}
    indexed: set[str] = set()
    quoted: set[str] = set()
    matches: dict[str, list[int]] = defaultdict(list)
    with session.execute(statement) as rows:
        for (
            chunk_id,
            doc_id,
            source,
            accession,
            available,
            section,
            text,
            cik,
            ticker,
            form,
            filed,
            period,
            kind,
            metadata,
            company,
        ) in rows:
            if (
                chunk_id <= 0
                or doc_id <= 0
                or source != "sec"
                or not _ACCESSION.fullmatch(accession or "")
            ):
                raise ValueError(f"invalid SEC source for chunk {chunk_id}")
            if documents.setdefault(accession, doc_id) != doc_id:
                raise ValueError(f"ambiguous filing accession {accession}")
            # A model may use one passage to propose a claim and a second to
            # verify it. Check the original identifiers even for uncited rows.
            for field, value in (
                ("ticker", ticker),
                ("company_name", company),
                ("accession_number", accession),
                ("filing_date", filed.isoformat() if filed is not None else None),
                ("section", section),
            ):
                if metadata and metadata.get(field) is not None and metadata[field] != value:
                    raise ValueError(f"chunk {chunk_id} has inconsistent {field}")
            emit(
                str(chunk_id),
                available,
                [accession, section, text, cik, ticker, form, str(filed), str(period), kind],
            )
            matched = set()
            for qid, ref in references.get(accession, ()):
                indexed.add(qid)
                if evidence_reference_matches(
                    ref, accession_number=accession, section=section, text=text
                ):
                    matched.add(qid)
                elif evidence_reference_matches(
                    ref, accession_number=accession, section=None, text=text
                ):
                    quoted.add(qid)
            for qid in matched:
                matches[qid].append(chunk_id)

    # Structured facts can open the answer gate even when no claim cites them.
    facts = (
        select(FinancialFact, Document.accession_number, Document.available_at)
        .join(Document, Document.id == FinancialFact.document_id)
        .where(
            FinancialFact.canonical_metric.is_not(None),
            FinancialFact.value.is_not(None),
            FinancialFact.accession_number.is_not(None),
        )
        .order_by(FinancialFact.id)
        .execution_options(yield_per=1000, autoflush=False)
    )
    with session.execute(facts) as rows:
        for fact, accession, available in rows:
            if fact.accession_number != accession or not _ACCESSION.fullmatch(accession or ""):
                raise ValueError(f"invalid filing for financial fact {fact.id}")
            if (
                available is None
                or fact.available_at is None
                or _utc(fact.available_at) < _utc(available)
            ):
                raise ValueError(f"invalid availability for financial fact {fact.id}")
            emit(
                f"fact:{fact.id}",
                fact.available_at,
                [
                    accession,
                    fact.ticker,
                    fact.canonical_metric,
                    fact.concept,
                    str(fact.value),
                    fact.unit,
                    str(fact.period_start),
                    str(fact.period_end),
                    fact.is_restatement,
                ],
            )

    snapshot = digest.hexdigest()
    for qid, question in roster.items():
        query = {
            "query_id": qid,
            "snapshot": snapshot,
            "evaluation": evaluation,
            "cutoff": cutoff,
            "should_abstain": question.should_abstain,
            "relevant": [{"id": str(i), "revision": 1} for i in matches[qid]],
        }
        if not question.should_abstain and question.relevant_evidence and not matches[qid]:
            if qid in quoted:
                query["missing_reason"] = "section_mismatch"
            elif qid in indexed:
                query["missing_reason"] = "missing_quote"
            else:
                query["missing_reason"] = "missing_filing"
        queries.write(_canonical_json(query) + "\n")
    return snapshot, evaluation
