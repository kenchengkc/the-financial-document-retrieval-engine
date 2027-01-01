import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import scripts.ingestion.verify_weekly_filings as cli
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from apps.api.app.db import Base
from apps.api.app.models import Chunk, Company, Document, DocumentElement, Embedding, IngestionRun
from fdre.ingestion.filing_verification import Sample, inspect_import, search_ranks

ACCESSION = "0000001234-26-000123"
URL = "https://www.sec.gov/Archives/edgar/data/1234/000000123426000123/test.htm"
PHRASE = "rising copper prices reduced manufacturing margins"


def test_verify_committed_batch_and_reject_missing_passages_or_embeddings() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        run = IngestionRun(
            run_key="selected",
            pipeline="keyword_filings",
            status="completed",
            config_json={"accessions": [ACCESSION]},
            stage_counts_json={"documents": 1, "chunks": 1},
            provider_usage_json={"new_embeddings": 0},
            failures_json=[],
            started_at=datetime(2027, 1, 2, 9, 27, tzinfo=UTC),
            completed_at=datetime(2027, 1, 2, 9, 32, tzinfo=UTC),
        )
        doc = Document(
            company=Company(cik="0000001234", ticker="TEST", name="Test Company"),
            accession_number=ACCESSION,
            source_type="sec",
            form_type="10-Q",
            primary_document_url=URL,
            available_at=datetime(2026, 12, 22, 15, tzinfo=UTC),
            metadata_json={"keyword_only": True},
        )
        chunk = Chunk(
            element=DocumentElement(document=doc, element_type="text"),
            document=doc,
            chunk_type="text",
            section="MD&A",
            chunk_text=PHRASE,
            metadata_json={"ticker": "TEST"},
            search_vector="copper",
        )
        session.add_all([run, doc, chunk])
        session.commit()
        with pytest.raises(ValueError):
            inspect_import(session, "different")
        batch = inspect_import(session, "selected")
        assert batch.documents == batch.passages == 1
        (sample,) = batch.samples
        assert sample.accession == ACCESSION and sample.phrase == PHRASE
        run.provider_usage_json = {"new_embeddings": 1}
        with pytest.raises(ValueError):
            inspect_import(session, "selected")
        run.provider_usage_json = {"new_embeddings": 0}
        other = IngestionRun(
            run_key="other",
            pipeline="ticker_batch",
            status="completed",
            config_json={},
            stage_counts_json={},
            failures_json=[],
            provider_usage_json={"new_embeddings": 1},
            started_at=run.started_at,
            completed_at=run.completed_at,
        )
        session.add(other)
        with pytest.raises(ValueError, match="overlapping"):
            inspect_import(session, "selected")
        session.delete(other)
        chunk.search_vector = None
        with pytest.raises(ValueError):
            inspect_import(session, "selected")
        chunk.search_vector = "copper"
        session.add(
            Embedding(chunk=chunk, provider="voyage", model="test", dimensions=1, vector=[1])
        )
        with pytest.raises(ValueError):
            inspect_import(session, "selected")


@pytest.mark.parametrize(
    ("date", "rank"),
    [("2026-12-22T15:00:00Z", 1), ("2026-12-23T15:00:00Z", None), (None, None)],
)
def test_rank_requires_expected_filing_and_availability(date: str | None, rank: int | None) -> None:
    sample = Sample("TEST", ACCESSION, "10-Q", datetime(2026, 12, 22, 15, tzinfo=UTC), URL, PHRASE)

    def respond(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        assert "accession_numbers" not in request.content.decode()
        metadata = {
            "ticker": "TEST",
            "source_url": URL,
            "accession_number": ACCESSION,
            "available_at": date,
        }
        result = {
            "chunk_id": 1,
            "text": PHRASE.upper(),
            "sparse_score": 0.5,
            "metadata": metadata,
        }
        base = {"query": PHRASE, "filters": {}, "latency_ms": 1}
        if request.url.path == "/search":
            return httpx.Response(200, json={**base, "rewritten_queries": [], "results": [result]})
        assert request.url.path == "/research/thematic-scan"
        result["metadata"] = {**metadata, "accession_number": "older"}
        issuer = {"ticker": "TEST", "company_name": "Test Company", "evidence": [result]}
        return httpx.Response(200, json={**base, "issuer_count": 1, "issuers": [issuer]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert search_ranks(client, sample) == (rank, None)


@pytest.mark.parametrize(("flag", "key"), [("false", "private-key"), ("true", "")])
def test_paid_configuration_stops_before_database_access(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, flag: str, key: str
) -> None:
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("VOYAGE_API_KEY", key)
    monkeypatch.setenv("PAID_EMBEDDING_INDEXING_ENABLED", flag)
    monkeypatch.setattr(sys, "argv", ["verify_weekly_filings", "search"])
    monkeypatch.setattr(cli, "create_db_engine", lambda *_: pytest.fail("unexpected connection"))
    with pytest.raises(SystemExit) as failure:
        cli.main()
    assert failure.value.code == 1
    assert "requires paid indexing off" in summary.read_text()
    assert "private" not in summary.read_text()


def test_billing_failure_keeps_private_details_out_of_summary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(**kwargs: object) -> str:
        raise ValueError("private response")

    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("NEON_ORG_ID", "org-private")
    monkeypatch.setenv("NEON_PROJECT_ID", "private-project")
    monkeypatch.setenv("NEON_BILLING_API_KEY", "private-key")
    monkeypatch.setenv("IMPORT_STARTED_AT", "2027-01-02T09:27:00Z")
    monkeypatch.setenv("IMPORT_COMPLETED_AT", "2027-01-02T09:29:00Z")
    monkeypatch.setattr(sys, "argv", ["verify_weekly_filings", "usage"])
    monkeypatch.setattr(cli, "measure_import_usage", fail)
    with pytest.raises(SystemExit) as failure:
        cli.main()
    assert failure.value.code == 1
    assert "Could not verify usage (ValueError)" in summary.read_text()
    assert "private" not in summary.read_text() + capsys.readouterr().out
