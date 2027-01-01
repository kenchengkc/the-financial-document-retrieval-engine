from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import ANY, Mock

import httpx
import pytest
import respx
import scripts.ingestion.weekly_filings as cli
from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.orm import Session

from apps.api.app.db import Base
from apps.api.app.models import Chunk, Company, Document, Embedding, IngestionRun
from apps.api.app.services.companies_service import get_coverage, refresh_company_snapshots
from apps.api.app.services.metric_snapshot_service import (
    read_metric_snapshot,
    write_metric_snapshot,
)
from fdre.ingestion import weekly_filings as weekly
from fdre.ingestion.filing_discovery import FilingCandidate
from fdre.ingestion.sec_client import SECClient

DAY = date(2026, 12, 18)
ACCESSIONS = ["0000320193-26-000001", "0000320193-26-000002"]


@pytest.fixture
def engine() -> Engine:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Company(cik="0000320193", ticker="AAPL", name="Apple Inc."))
        write_metric_snapshot(session, metric_key="thematic-v1:test", payload={"old": True})
        refresh_company_snapshots(session)
    return engine


@pytest.fixture
def client(tmp_path: Path) -> SECClient:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/master.idx"):
            lines = ["CIK|Company Name|Form Type|Date Filed|Filename"]
            lines.extend(f"320193|Apple|10-Q|{DAY}|edgar/data/320193/{a}.txt" for a in ACCESSIONS)
            return httpx.Response(200, text="\n".join(lines))
        if request.url.path.endswith("CIK0000320193.json"):
            recent = {
                "accessionNumber": ACCESSIONS,
                "form": ["10-Q"] * 2,
                "filingDate": [DAY.isoformat()] * 2,
                "reportDate": ["2026-06-30", "2026-09-30"],
                "acceptanceDateTime": [f"{DAY}T19:00:00Z"] * 2,
                "primaryDocument": ["quarter.htm"] * 2,
            }
            return httpx.Response(
                200, json={"cik": "320193", "tickers": ["AAPL"], "filings": {"recent": recent}}
            )
        assert request.url.path.endswith("/quarter.htm")
        period = (
            "2026-06-30" if ACCESSIONS[0].replace("-", "") in request.url.path else "2026-09-30"
        )
        html = f"""<html xmlns="http://www.w3.org/1999/xhtml"
            xmlns:x="http://www.xbrl.org/2003/instance"
            xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
            xmlns:dei="http://xbrl.sec.gov/dei/2026"><body>
          <x:context id="c1"><x:entity>
            <x:identifier scheme="http://www.sec.gov/CIK">0000320193</x:identifier>
          </x:entity><x:period><x:startDate>2026-01-01</x:startDate>
            <x:endDate>{period}</x:endDate></x:period></x:context>
          <ix:nonNumeric name="dei:DocumentType" contextRef="c1">10-Q</ix:nonNumeric>
          <ix:nonNumeric name="dei:EntityCentralIndexKey" contextRef="c1">0000320193</ix:nonNumeric>
          <p>Demand for devices grew.</p></body></html>"""
        return httpx.Response(200, text=html)

    return SECClient(
        user_agent="FDRE tests test@example.com",
        cache_dir=tmp_path,
        requests_per_second=1000,
        http_client=httpx.Client(transport=httpx.MockTransport(respond)),
    )


def test_weekly_import_resumes_same_day_backlog_without_duplicate_writes(
    engine: Engine, client: SECClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(weekly, "MAX_FILINGS", 1)
    first = weekly.weekly_import(engine, client, through=DAY)
    assert first["added"] == first["deferred"] == 1
    replay = weekly.weekly_import(engine, client, through=DAY)
    assert replay["added"] == 0 and not replay.get("run_key")
    assert weekly.weekly_import(engine, client, through=DAY + timedelta(days=7))["added"] == 1
    assert weekly.weekly_import(engine, client, through=DAY + timedelta(days=14))["added"] == 0
    with Session(engine) as session:
        assert sorted(session.scalars(select(Document.accession_number))) == ACCESSIONS
        assert session.scalar(select(func.count()).select_from(IngestionRun)) == 2
        assert session.scalar(select(Embedding.id)) is None
        assert read_metric_snapshot(session, "thematic-v1:test") is None
        counts = get_coverage(session)
        assert counts.document_count == counts.searchable_filing_count == 2
        assert counts.chunk_count == session.scalar(select(func.count()).select_from(Chunk))
        assert counts.latest_filing_date == DAY
        assert counts.last_embedding_update_at is None


def test_failed_publication_retries_without_advancing_checkpoint(
    engine: Engine, client: SECClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("checkpoint failed")

    with monkeypatch.context() as patch:
        patch.setattr(weekly, "write_metric_snapshot", fail)
        with pytest.raises(RuntimeError, match="checkpoint failed"):
            weekly.weekly_import(engine, client, through=DAY)
    with Session(engine) as session:
        assert session.scalar(select(Document.id)) is None
        assert session.scalar(select(IngestionRun.id)) is None
        assert read_metric_snapshot(session, weekly.CHECKPOINT) is None
        assert read_metric_snapshot(session, "thematic-v1:test") == {"old": True}
        assert get_coverage(session).document_count == 0
    assert weekly.weekly_import(engine, client, through=DAY)["added"] == 2


@pytest.mark.parametrize("cap", ["MAX_PASSAGES", "MAX_SOURCE_BYTES"])
def test_oversized_filing_stops_before_writes(
    engine: Engine, client: SECClient, cap: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(weekly, cap, 0)
    with pytest.raises(ValueError, match="exceeds batch budget"):
        weekly.weekly_import(engine, client, through=DAY)
    with Session(engine) as session:
        assert read_metric_snapshot(session, weekly.CHECKPOINT) is None


def test_daily_check_and_expired_approval_never_connect(
    client: SECClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(SECClient, "from_settings", lambda: client)
    monkeypatch.setattr(cli, "previous_weekday", lambda _: DAY)
    monkeypatch.setattr(cli, "create_db_engine", lambda: pytest.fail("unexpected connection"))
    monkeypatch.setattr(sys, "argv", ["weekly_filings"])
    cli.main()
    monkeypatch.setattr(sys, "argv", ["weekly_filings", "--publish"])
    monkeypatch.setenv("KEYWORD_IMPORT_MONTH", "2001-01")
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2


def test_backlog_cannot_hide_the_current_week(
    engine: Engine, client: SECClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    current = date(2027, 4, 8)
    days = (weekly.FIRST_DAY, current)
    filings = tuple(
        FilingCandidate("AAPL", "0000320193", "10-Q", day, number)
        for day, number in zip(days, ACCESSIONS, strict=True)
    )
    seen: list[date] = []

    def discover(_: SECClient, *, filed_from: date, filed_to: date) -> tuple[FilingCandidate, ...]:
        return tuple(f for f in filings if filed_from <= f.filing_date <= filed_to)

    def collect(missing: list[FilingCandidate], _: SECClient) -> list[object]:
        seen.extend(f.filing_date for f in missing)
        return []

    monkeypatch.setattr(weekly, "discover_filings", discover)
    monkeypatch.setattr(weekly, "prepare_batch", collect)
    report = weekly.weekly_import(engine, client, through=current)
    assert seen == [current, weekly.FIRST_DAY]
    assert report["resume"] == weekly.FIRST_DAY.isoformat()


def test_first_check_in_january_uses_the_last_published_quarter() -> None:
    assert weekly.previous_weekday(date(2027, 1, 2)) == date(2026, 12, 31)
    assert weekly.previous_weekday(date(2027, 1, 4)) == date(2026, 12, 31)
    assert weekly.previous_weekday(date(2027, 1, 5)) == date(2027, 1, 4)


@pytest.mark.parametrize(
    "snapshot", ["missing", "malformed", "unauthorized", "timeout", "stale", "over", "within"]
)
def test_saturday_budget_before_any_database_access(
    snapshot: str,
    tmp_path: Path,
    engine: Engine,
    client: SECClient,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    now = datetime(2027, 1, 16, 15, tzinfo=UTC)
    clock = Mock()
    clock.now.return_value = now
    monkeypatch.setattr(cli, "datetime", clock)
    monkeypatch.setattr(sys, "argv", ["weekly_filings", "--publish"])
    monkeypatch.setattr(SECClient, "from_settings", lambda: client)
    monkeypatch.setattr(cli, "previous_weekday", lambda _: DAY)
    monkeypatch.setenv("KEYWORD_IMPORT_MONTH", "2027-01")
    receipt = tmp_path / "outputs"
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_OUTPUT", str(receipt))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("DATABASE_URL", "sqlite+pysqlite:///:memory:")
    monkeypatch.setenv("NEON_ORG_ID", "org-example")
    monkeypatch.setenv("NEON_BILLING_API_KEY", "" if snapshot == "missing" else "private-token")
    if snapshot in {"over", "within", "stale"}:
        snapshot_json = json.dumps(
            {
                "current_usage_cents": 457 if snapshot == "over" else 456,
                "usage_observed_at": "2027-01-09T14:00:00Z"
                if snapshot == "stale"
                else "2027-01-16T14:00:00Z",
                "period_ends_at": "2027-02-01T00:00:00Z",
            }
        )
    else:
        snapshot_json = "private error message"
    schema_check = Mock()
    create_engine = Mock(return_value=engine)
    monkeypatch.setattr("alembic.command.current", schema_check)
    monkeypatch.setattr(cli, "create_db_engine", create_engine)
    with respx.mock(assert_all_called=False) as router:
        billing = router.get(
            "https://console.neon.tech/api/v2/organizations/org-example/billing/spending_limit",
            headers={"Authorization": "Bearer private-token"},
        )
        if snapshot == "timeout":
            billing.mock(side_effect=httpx.ReadTimeout("private timeout"))
        else:
            billing.respond(403 if snapshot == "unauthorized" else 200, text=snapshot_json)
        cli.main()
        assert billing.call_count == (0 if snapshot == "missing" else 1)

    output = capsys.readouterr().out
    assert "private" not in output
    if snapshot == "within":
        schema_check.assert_called_once_with(ANY, check_heads=True)
        create_engine.assert_called_once()
        assert '"added": 2' in output
        with Session(engine) as session:
            run_key = session.scalars(select(IngestionRun.run_key)).one()
        assert receipt.read_text().splitlines() == [
            "budget_checked=true",
            f"run_key={run_key}",
            f"started_at={now.isoformat()}",
            f"completed_at={now.isoformat()}",
        ]
        assert "Imported 2" in summary.read_text()
    else:
        assert "Import paused" in output
        assert "Import paused" in summary.read_text()
        if snapshot == "over":
            assert receipt.read_text().splitlines() == ["budget_checked=true"]
        else:
            assert not receipt.exists()
        assert "reports found: 2" in output
        schema_check.assert_not_called()
        create_engine.assert_not_called()


def test_manual_budget_check_only_reads_billing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["weekly_filings", "--check-budget"])
    monkeypatch.setattr(SECClient, "from_settings", lambda: pytest.fail("unexpected SEC access"))
    monkeypatch.setattr(cli, "create_db_engine", lambda: pytest.fail("unexpected database access"))
    monkeypatch.setenv("NEON_ORG_ID", "org-example")
    monkeypatch.setenv("NEON_BILLING_API_KEY", "private-token")
    clock = Mock()
    before_request = datetime(2027, 1, 15, 15, tzinfo=UTC)
    clock.now.side_effect = [before_request, before_request + timedelta(seconds=2)]
    monkeypatch.setattr(cli, "datetime", clock)
    with respx.mock() as router:
        router.get(
            "https://console.neon.tech/api/v2/organizations/org-example/billing/spending_limit"
        ).respond(
            200,
            json={
                "current_usage_cents": 300,
                "usage_observed_at": "2027-01-15T15:00:01Z",
                "period_ends_at": "2027-02-01T00:00:00Z",
                "status": "off",
            },
        )
        cli.main()
    assert "Neon billing verified" in capsys.readouterr().out


def test_manual_billing_verification_fails_when_access_is_denied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "argv", ["weekly_filings", "--check-budget"])
    monkeypatch.setenv("NEON_ORG_ID", "org-example")
    monkeypatch.setenv("NEON_BILLING_API_KEY", "private-token")
    with respx.mock() as router:
        router.get(
            "https://console.neon.tech/api/v2/organizations/org-example/billing/spending_limit"
        ).respond(403, text="private response")
        with pytest.raises(SystemExit, match="Neon billing returned HTTP 403") as failure:
            cli.main()
    assert "private" not in str(failure.value)
