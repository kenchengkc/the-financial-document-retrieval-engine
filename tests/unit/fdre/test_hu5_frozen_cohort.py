from __future__ import annotations

import gzip
import hashlib
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from apps.api.app.db import Base
from apps.api.app.models import Company, Document, DocumentElement
from fdre.parsing.html_filing_parser import HtmlFilingParser
from fdre.research import hu5_filing_snapshot as snapshot
from fdre.research import hu5_frozen_cohort as cohort
from fdre.research.experiments.event_study import FilingEvent
from fdre.research.historical_universe import SecurityIdentityRecord, UniverseMembershipRecord
from fdre.research.hu5_filing_snapshot import FrozenHU5Filing
from fdre.research.hu5_multiclass import resolve_hu5_events_multiclass
from fdre.research.hu5_universe import HU5UniverseRecords, build_hu5_universe_gate
from fdre.research.signals.risk_churn_acceleration import build_risk_churn_acceleration_events


def test_frozen_issuers_match_the_original_actions_lineage() -> None:
    ciks = sorted({row.cik for row in snapshot.load_hu5_filing_snapshot()})
    # Sorted CIKs from universe-event-lineage.json, Actions run 34055143306.
    assert hashlib.sha256("\n".join(ciks).encode()).hexdigest() == (
        "086f05ecabade72c76489e01ee9e82e0eb1a592d368f3939b103013b97bb3d81"
    )


def test_replay_uses_frozen_times_and_requires_exact_content_for_both_priors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    cik = "0000001234"
    raw = b"<html><body><h2>Item 1A. Risk Factors</h2><p>Original risk passage.</p></body></html>"
    filings = []
    for index, year in enumerate((2023, 2024, 2025), start=1):
        accepted = datetime(year, 6, 3, 21, tzinfo=UTC)
        filings.append(
            FrozenHU5Filing(
                document_id=index,
                company_id=4,
                ticker="AAA",
                cik=cik,
                sector="Energy",
                accession_number=f"A{year}",
                form_type="10-K",
                period_end_date=date(year, 3, 31),
                available_at=accepted,
                accepted_at=accepted,
                is_amendment=False,
                sha256_hash=hashlib.sha256(raw).hexdigest() if index == 1 else str(year) * 16,
            )
        )
    monkeypatch.setattr(cohort, "load_hu5_filing_snapshot", lambda: tuple(filings))
    start = date(2023, 1, 1)
    records = HU5UniverseRecords(
        memberships=(
            UniverseMembershipRecord(
                universe_code="sp500",
                security_id=1,
                effective_from=start,
                effective_to=None,
                source_hash="membership",
                verification_status="verified",
            ),
        ),
        identities=(
            SecurityIdentityRecord(
                security_id=1,
                cik=cik,
                symbol="HIST",
                effective_from=start,
                effective_to=None,
                source_hash="identity",
                verification_status="verified",
            ),
        ),
    )
    gate = build_hu5_universe_gate(
        records, universe_code="sp500", window_start=start, window_end=date(2025, 8, 1)
    )
    event = FilingEvent(
        ticker="AAA",
        accession_number="A2025",
        available_at=filings[2].available_at,
        max_source_available_at=filings[2].available_at,
    )
    expected = resolve_hu5_events_multiclass(
        [event], cik_by_accession={"A2025": cik}, records=records, gate=gate
    )
    monkeypatch.setattr(cohort, "FROZEN_OUTCOME_MAPPING_ID", expected.outcome_mapping_id)
    frozen = cohort.FrozenHU5Panel.load(gate)
    mapping = frozen.resolve_mapping(records, gate)
    assert mapping == expected
    assert mapping.events[0].feature_value is None

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        company = Company(id=20, cik=cik, ticker="CHANGED", name="Example", sector="Industrials")
        for i, (filing, passage) in enumerate(
            zip(filings, ["original", "amended", "amended"], strict=True)
        ):
            doc = Document(
                id=50 + i,
                company=company,
                source_type="sec",
                form_type=filing.form_type,
                accession_number=filing.accession_number,
                sha256_hash=filing.sha256_hash,
                available_at=filing.available_at + timedelta(hours=4),
            )
            if i == 0:
                for item in HtmlFilingParser().parse(raw):
                    doc.elements.append(
                        DocumentElement(
                            element_type=item.element_type,
                            section=item.section,
                            text=item.text,
                            markdown=item.markdown,
                            reading_order=item.reading_order,
                        )
                    )
            else:
                doc.elements.append(
                    DocumentElement(
                        element_type="text", section="Risk Factors", text=passage, reading_order=1
                    )
                )
        session.add(company)
        session.commit()

        panel, sectors = frozen.build_feature_panel(session, mapping, source_dir=tmp_path)
        events = build_risk_churn_acceleration_events(panel.rows)
        assert len(events) == 1
        assert events[0].feature_value == 1.0
        assert events[0].ticker == "AAA"
        assert events[0].available_at == event.available_at
        assert events[0].feature_lineage is not None
        assert events[0].feature_lineage.source_available_at == {
            f.accession_number: f.available_at for f in filings
        }
        assert sectors["A2025"] == "Energy"

        oldest = session.scalars(select(Document).where(Document.accession_number == "A2023")).one()
        oldest.sha256_hash = "0" * 64
        session.commit()
        with pytest.raises(cohort.FrozenHU5SourcesUnavailableError) as error:
            frozen.build_feature_panel(session, mapping, source_dir=tmp_path)
        assert error.value.mismatches == [
            cohort.FrozenHU5SourceMismatch("A2023", filings[0].sha256_hash, "0" * 64)
        ]

        original_file = tmp_path / f"{filings[0].sha256_hash}.htm"
        original_file.write_bytes(b"replacement")
        with pytest.raises(cohort.FrozenHU5SourcesUnavailableError) as error:
            frozen.build_feature_panel(session, mapping, source_dir=tmp_path)
        assert error.value.mismatches[0].cached_sha256 == hashlib.sha256(b"replacement").hexdigest()
        original_file.write_bytes(raw)
        recovered, _ = frozen.build_feature_panel(session, mapping, source_dir=tmp_path)
        assert recovered == panel
        assert oldest.sha256_hash == "0" * 64

        # The first comparison replaces the heading and paragraph with one new passage.
        csv_data = (
            b"document_id,prior_document_id,added,removed,current_passages,previous_passages\n"
            b"2,1,1,2,1,2\n"
            b"3,2,0,0,1,1\n"
        )
        cache_file = tmp_path / "hu5_risk_changes_20260907.csv.gz"
        cache_file.write_bytes(gzip.compress(csv_data))
        monkeypatch.setattr(snapshot, "files", lambda _: tmp_path)
        monkeypatch.setattr(
            snapshot, "HU5_RISK_CHANGES_SHA256", hashlib.sha256(csv_data).hexdigest()
        )
        original_file.unlink()
        with Session() as disconnected:
            compact, compact_sectors = frozen.build_feature_panel(disconnected, mapping)
        assert (compact, compact_sectors) == (panel, sectors)
        assert build_risk_churn_acceleration_events(compact.rows) == events

        wrong_prior = csv_data.replace(b"3,2,", b"3,1,")
        cache_file.write_bytes(gzip.compress(wrong_prior))
        with pytest.raises(ValueError, match="SHA-256"):
            frozen.build_feature_panel(session, mapping)
        monkeypatch.setattr(
            snapshot, "HU5_RISK_CHANGES_SHA256", hashlib.sha256(wrong_prior).hexdigest()
        )
        with pytest.raises(ValueError, match="filing pairs"):
            frozen.build_feature_panel(session, mapping)
