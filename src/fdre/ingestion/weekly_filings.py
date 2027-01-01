"""Reconcile the SEC index with stored accessions, in a bounded weekly transaction."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from time import perf_counter
from uuid import uuid4

from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from apps.api.app.models import Company, Document, IngestionRun
from apps.api.app.services import companies_service
from apps.api.app.services.metric_snapshot_service import (
    delete_metric_snapshots,
    read_metric_snapshot,
    write_metric_snapshot,
)
from apps.api.app.services.research_cache import invalidate_research_query_cache
from fdre.ingestion.filing_discovery import FilingCandidate, discover_filings
from fdre.ingestion.keyword_import import (
    PreparedKeywordFiling,
    prepare_keyword_filing,
    write_keyword_filing,
)
from fdre.ingestion.sec_client import SECClient

# Include the last paid run's filing day, since it ended before the SEC closed.
FIRST_DAY = date(2026, 11, 2)
CHECKPOINT = "weekly-filings:resume"
MAX_FILINGS = 64
MAX_PASSAGES = 50_000
MAX_SOURCE_BYTES = 128 * 1024**2


def previous_weekday(today: date) -> date:
    day = today - timedelta(days=1)
    # The new Q1 index is unavailable until EDGAR reopens after New Year's Day.
    while day.weekday() >= 5 or (day.month, day.day) == (1, 1):
        day -= timedelta(days=1)
    return day


def pending_filings(session: Session, filings: Sequence[FilingCandidate]) -> list[FilingCandidate]:
    """Reject conflicting identifiers before downloading any filing text."""
    existing = {
        row.accession_number: (row.cik, row.form_type, row.filing_date)
        for row in session.execute(
            select(Document.accession_number, Company.cik, Document.form_type, Document.filing_date)
            .join(Company, Company.id == Document.company_id)
            .where(Document.accession_number.in_([f.accession_number for f in filings]))
        )
    }
    pending = []
    for filing in filings:
        stored = existing.get(filing.accession_number)
        if stored is None:
            pending.append(filing)
        elif stored != (filing.cik, filing.form_type, filing.filing_date):
            raise ValueError(f"Conflicting stored filing: {filing.accession_number}")
    return pending


def prepare_batch(
    pending: Sequence[FilingCandidate], client: SECClient
) -> list[PreparedKeywordFiling]:
    prepared: list[PreparedKeywordFiling] = []
    passages = source_bytes = 0
    for candidate in pending[:MAX_FILINGS]:
        filing = prepare_keyword_filing(candidate, client)
        passages += len(filing.chunks)
        source_bytes += filing.raw_size_bytes
        if passages > MAX_PASSAGES or source_bytes > MAX_SOURCE_BYTES:
            if not prepared:
                raise ValueError(f"Filing exceeds batch budget: {candidate.accession_number}")
            break
        prepared.append(filing)
    return prepared


def publish_batch(
    session: Session, batch: Sequence[PreparedKeywordFiling], *, started_at: datetime, run_key: str
) -> int:
    """Commit the run receipt, coverage and passages together in the caller's transaction."""
    additions: dict[str, list[int]] = defaultdict(list)
    accessions: list[str] = []
    for filing in batch:
        result = write_keyword_filing(session, filing)
        if result is not None:
            ticker, count = result
            additions[ticker].append(count)
            accessions.append(filing.candidate.accession_number)
    if not accessions:
        return 0

    completed_at = datetime.now(UTC)
    passages = sum(sum(counts) for counts in additions.values())
    session.add(
        IngestionRun(
            run_key=run_key,
            pipeline="keyword_filings",
            status="completed",
            config_json={"accessions": accessions},
            stage_counts_json={"documents": len(accessions), "chunks": passages},
            provider_usage_json={"new_embeddings": 0},
            failures_json=[],
            started_at=started_at,
            completed_at=completed_at,
            latency_ms=round((completed_at - started_at).total_seconds() * 1000),
        )
    )
    session.flush()
    companies_service.record_keyword_additions(session, dict(additions), completed_at)
    invalidate_research_query_cache(session)
    # Rebuild the expensive operational audit only on an explicit audit request.
    delete_metric_snapshots(session, prefixes=("research-console:quality:",))
    return len(accessions)


def weekly_import(engine: Engine, client: SECClient, *, through: date) -> dict[str, int | str]:
    """Fetch outside transactions. Recheck every insert under the shared ingestion lock."""
    started = datetime.now(UTC)
    with Session(engine) as session:
        checkpoint = read_metric_snapshot(session, CHECKPOINT)
    if checkpoint and through <= date.fromisoformat(checkpoint["checked_through"]):
        return {"status": "already_checked", "added": 0}
    resume = date.fromisoformat(checkpoint["resume"]) if checkpoint else FIRST_DAY
    # Revisit a full weekly EDGAR revision, without abandoning deferred accessions.
    start = max(FIRST_DAY, resume - timedelta(days=8))
    end = min(through, start + timedelta(days=92))
    filings = discover_filings(client, filed_from=start, filed_to=end)
    if end < through:
        # An older backlog must not hide current reports. Keep the two windows disjoint.
        recent_start = max(end + timedelta(days=1), through - timedelta(days=13))
        filings += discover_filings(client, filed_from=recent_start, filed_to=through)
    with Session(engine) as session:
        missing = pending_filings(session, filings)
    # Prioritize new reports while carrying the oldest unprocessed date forward.
    missing.reverse()
    batch = prepare_batch(missing, client)
    deferred = missing[len(batch) :]
    resume = min(end, deferred[-1].filing_date) if deferred else end
    run_key = uuid4().hex
    before_write = perf_counter()
    with Session(engine) as session, session.begin():
        if engine.dialect.name == "postgresql":
            session.execute(text("SET LOCAL statement_timeout = '30s'"))
        added = publish_batch(session, batch, started_at=started, run_key=run_key)
        write_metric_snapshot(
            session,
            metric_key=CHECKPOINT,
            payload={"resume": resume.isoformat(), "checked_through": through.isoformat()},
        )
    if added:
        companies_service.clear_coverage_cache()
    return {
        "from": start.isoformat(),
        "backlog_through": end.isoformat(),
        "checked_through": through.isoformat(),
        "resume": resume.isoformat(),
        "found": len(filings),
        "added": added,
        "run_key": run_key if added else "",
        "deferred": len(deferred),
        "write_ms": round((perf_counter() - before_write) * 1000),
    }
