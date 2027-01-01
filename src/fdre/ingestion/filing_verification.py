"""Check a committed keyword batch and exercise the two public retrieval paths."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from apps.api.app.models import Chunk, Company, Document, IngestionRun
from apps.api.app.schemas.search import SearchResponse
from fdre.ingestion.weekly_filings import MAX_FILINGS
from fdre.research.thematic import ThematicScanResponse
from fdre.retrieval.query import RetrievalCandidate

_API = "https://api.thefdre.com"


class VerificationError(ValueError):
    """A failure that is safe to display in a public job summary."""


@dataclass(frozen=True)
class Sample:
    ticker: str
    accession: str
    form: str
    available_at: datetime
    url: str
    phrase: str


@dataclass(frozen=True)
class Batch:
    documents: int
    passages: int
    samples: list[Sample]


def _phrase(session: Session, document_id: int) -> str:
    # Choose the phrase before seeing either ranking.
    passages = session.scalars(
        select(Chunk.chunk_text)
        .where(Chunk.document_id == document_id, Chunk.chunk_type == "text")
        .order_by((Chunk.section == "MD&A").desc().nulls_last(), Chunk.id)
        .limit(20)
    )
    phrases = (
        match
        for passage in passages
        for match in re.findall(r"\b[A-Za-z]{3,}(?: [A-Za-z]{3,}){5}\b", passage.lower())
    )
    return max(phrases, key=len, default="")


def inspect_import(session: Session, run_key: str) -> Batch:
    run = session.scalar(select(IngestionRun).where(IngestionRun.run_key == run_key))
    if (
        not run
        or run.pipeline != "keyword_filings"
        or run.status != "completed"
        or not run.completed_at
    ):
        raise VerificationError("Missing completed keyword import")
    accessions = run.config_json.get("accessions")
    if (
        not isinstance(accessions, list)
        or not 0 < len(accessions) <= MAX_FILINGS
        or len(set(accessions)) != len(accessions)
        or len(accessions) != run.stage_counts_json.get("documents")
    ):
        raise VerificationError("Invalid filing list on import receipt")
    if run.provider_usage_json.get("new_embeddings") != 0 or run.estimated_cost_usd:
        raise VerificationError("Import receipt does not confirm zero indexing cost")
    concurrent = session.scalar(
        select(IngestionRun.id)
        .where(
            IngestionRun.started_at <= run.completed_at,
            IngestionRun.completed_at >= run.started_at,
            or_(
                IngestionRun.provider_usage_json["new_embeddings"].as_integer() > 0,
                IngestionRun.estimated_cost_usd > 0,
            ),
        )
        .limit(1)
    )
    if concurrent is not None:
        raise VerificationError("An overlapping ingestion reported embeddings or provider cost")

    rows = session.execute(
        select(
            Document.id,
            Document.accession_number,
            Company.ticker,
            Document.form_type,
            Document.available_at,
            Document.primary_document_url,
            func.count(Chunk.id).label("passages"),
            func.count(Chunk.search_vector).label("indexed"),
        )
        .join(Company, Company.id == Document.company_id)
        .join(Chunk, Chunk.document_id == Document.id)
        .where(
            Document.accession_number.in_(accessions),
            Document.metadata_json["keyword_only"].as_boolean().is_(True),
        )
        .group_by(Document.id, Company.ticker)
        .order_by(Document.id)
    ).all()
    passages = sum(row.passages for row in rows)
    if (
        sorted(row.accession_number for row in rows) != sorted(accessions)
        or passages != run.stage_counts_json.get("chunks")
        or any(row.indexed != row.passages for row in rows)
    ):
        raise VerificationError("Keyword coverage differs from the import receipt")
    embedded = session.scalar(
        select(Chunk.id)
        .where(Chunk.document_id.in_([row.id for row in rows]), Chunk.embeddings.any())
        .limit(1)
    )
    if embedded is not None:
        raise VerificationError("Found embeddings for a filing in this keyword batch")

    samples: dict[str, Sample] = {}
    for row in rows:
        if row.form_type in samples:
            continue
        phrase = _phrase(session, row.id)
        if (
            not phrase
            or not row.available_at
            or not re.fullmatch(r"[A-Z.\-]{1,12}", row.ticker or "")
            or row.form_type not in {"10-K", "10-Q"}
            or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", row.accession_number)
            or f"/{row.accession_number.replace('-', '')}/" not in (row.primary_document_url or "")
            or not re.fullmatch(
                r"https://www\.sec\.gov/Archives/edgar/data/\d+/\d+/[\w.-]+",
                row.primary_document_url or "",
            )
        ):
            raise VerificationError("Could not verify the sample filing or select a test phrase")
        samples[row.form_type] = Sample(
            row.ticker,
            row.accession_number,
            row.form_type,
            row.available_at if row.available_at.tzinfo else row.available_at.replace(tzinfo=UTC),
            row.primary_document_url,
            phrase,
        )
    return Batch(len(rows), passages, list(samples.values()))


def _matches(hit: RetrievalCandidate, sample: Sample) -> bool:
    fields = hit.metadata
    try:
        available_at = datetime.fromisoformat(fields.get("available_at") or "")
    except (TypeError, ValueError):
        return False
    return (
        fields.get("ticker") == sample.ticker
        and fields.get("accession_number") == sample.accession
        and fields.get("source_url") == sample.url
        and available_at == sample.available_at
        and sample.phrase in " ".join(hit.text.lower().split())
        and (hit.sparse_score or 0) > 0
        and hit.dense_score is None
    )


def search_ranks(client: httpx.Client, sample: Sample) -> tuple[int | None, int | None]:
    search = client.post(
        f"{_API}/search",
        json={
            "query": sample.phrase,
            "filters": {"tickers": [sample.ticker]},
            "top_k": 8,
        },
    )
    search.raise_for_status()
    hits = SearchResponse.model_validate_json(search.content).results
    screen = client.post(
        f"{_API}/research/thematic-scan",
        json={
            "query": sample.phrase,
            "issuers": 6,
            "results_per_issuer": 1,
        },
    )
    screen.raise_for_status()
    issuers = ThematicScanResponse.model_validate_json(screen.content).issuers
    return (
        next((i for i, hit in enumerate(hits, 1) if _matches(hit, sample)), None),
        next(
            (
                i
                for i, issuer in enumerate(issuers, 1)
                if issuer.ticker == sample.ticker
                and any(_matches(hit, sample) for hit in issuer.evidence)
            ),
            None,
        ),
    )
