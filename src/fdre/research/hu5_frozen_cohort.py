"""Rebuild the September HU-5 filing cohort and verify its feature inputs."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.app.models import Company, Document
from fdre.parsing.sec_provenance import parse_sec_filing_bytes
from fdre.research.experiments.event_study import FilingEvent
from fdre.research.experiments.panel_replay import _select_panel_documents
from fdre.research.hu5_filing_snapshot import (
    FrozenHU5Filing,
    load_hu5_filing_snapshot,
    load_hu5_risk_changes,
)
from fdre.research.hu5_multiclass import HU5AmendedResolvedEvents, resolve_hu5_events_multiclass
from fdre.research.hu5_universe import (
    HU5UniverseGate,
    HU5UniverseRecords,
    build_hu5_universe_gate,
    load_hu5_universe_records,
)
from fdre.research.panel import (
    LEGACY_PANEL_VERSION,
    PanelElement,
    ResearchPanel,
    ResearchPanelQuery,
    RiskChangeMetrics,
    _build_row,
    _corpus_snapshot_id,
    _load_panel_elements,
    validate_point_in_time_rows,
)

UNIVERSE_CODE = "sp500"
RESEARCH_WINDOW_START = date(2010, 1, 1)
RESEARCH_WINDOW_END = date(2026, 9, 1)
FROZEN_OUTCOME_MAPPING_ID = "17c668c61da943beb48c9f3dd58325ab7222bb3836d21774eacfa07b0f704cd2"


def load_flagship_universe(session: Session) -> tuple[HU5UniverseRecords, HU5UniverseGate]:
    records = load_hu5_universe_records(
        session,
        universe_code=UNIVERSE_CODE,
        window_start=RESEARCH_WINDOW_START,
        window_end=RESEARCH_WINDOW_END,
    )
    gate = build_hu5_universe_gate(
        records,
        universe_code=UNIVERSE_CODE,
        window_start=RESEARCH_WINDOW_START,
        window_end=RESEARCH_WINDOW_END,
    )
    return records, gate


@dataclass(frozen=True, slots=True)
class FrozenHU5SourceMismatch:
    accession_number: str
    expected_sha256: str | None
    observed_sha256: str | None
    cached_sha256: str | None = None


class FrozenHU5SourcesUnavailableError(ValueError):
    def __init__(self, mismatches: list[FrozenHU5SourceMismatch]) -> None:
        self.mismatches = mismatches
        super().__init__(f"{len(mismatches)} frozen HU-5 source filings are missing or changed")


@dataclass(frozen=True, slots=True)
class FrozenHU5Panel:
    query: ResearchPanelQuery
    documents: list[Document]
    priors: dict[int, Document | None]
    panel_version: str

    @classmethod
    def load(cls, gate: HU5UniverseGate) -> FrozenHU5Panel:
        return cls.from_filings(
            load_hu5_filing_snapshot(),
            start=date.fromisoformat(gate.window_start),
            end=date.fromisoformat(gate.window_end),
            panel_version=LEGACY_PANEL_VERSION,
        )

    @classmethod
    def from_filings(
        cls,
        filings: tuple[FrozenHU5Filing, ...],
        *,
        start: date,
        end: date,
        panel_version: str,
    ) -> FrozenHU5Panel:
        # These objects belong only to this replay and never enter a database session.
        companies: dict[int, Company] = {}
        documents = []
        for item in filings:
            if item.company_id not in companies:
                companies[item.company_id] = Company(
                    id=item.company_id, cik=item.cik, ticker=item.ticker, sector=item.sector
                )
            documents.append(
                Document(
                    id=item.document_id,
                    company_id=item.company_id,
                    company=companies[item.company_id],
                    accession_number=item.accession_number,
                    form_type=item.form_type,
                    period_end_date=item.period_end_date,
                    accepted_at=item.accepted_at,
                    available_at=item.available_at,
                    is_amendment=item.is_amendment,
                    sha256_hash=item.sha256_hash,
                )
            )
        query = ResearchPanelQuery(
            ciks=sorted(company.cik for company in companies.values()),
            period_end_from=start,
            period_end_to=end,
            features=["risk_changes"],
            limit=10_000,
        )
        selected, priors = _select_panel_documents(
            documents, query, latest_with_priors_only=False, panel_version=panel_version
        )
        return cls(query, selected, priors, panel_version)

    def resolve_mapping(
        self, records: HU5UniverseRecords, gate: HU5UniverseGate
    ) -> HU5AmendedResolvedEvents:
        events = []
        ciks = {}
        for document in self.documents:
            prior = self.priors[document.id]
            # Acceleration requires a comparable prior panel row with its own prior.
            # The value of its passage churn never enters the security mapping.
            if prior is None or self.priors.get(prior.id) is None or document.available_at is None:
                continue
            ciks[document.accession_number] = document.company.cik
            events.append(
                FilingEvent(
                    ticker=document.company.ticker or f"CIK:{document.company.cik}",
                    accession_number=document.accession_number,
                    available_at=document.available_at,
                    max_source_available_at=document.available_at,
                )
            )
        resolved = resolve_hu5_events_multiclass(
            events, cik_by_accession=ciks, records=records, gate=gate
        )
        if (
            resolved.unresolved_accessions
            or resolved.outcome_mapping_id != FROZEN_OUTCOME_MAPPING_ID
        ):
            raise ValueError(
                f"Frozen HU-5 filing mapping changed: expected {FROZEN_OUTCOME_MAPPING_ID}, "
                f"observed {resolved.outcome_mapping_id}, "
                f"unresolved accessions {list(resolved.unresolved_accessions)}"
            )
        return resolved

    def _source_documents(self) -> dict[int, Document]:
        sources = {doc.id: doc for doc in self.documents}
        sources.update((doc.id, doc) for doc in self.priors.values() if doc is not None)
        return sources

    def build_feature_panel(
        self,
        session: Session,
        resolved: HU5AmendedResolvedEvents,
        *,
        source_dir: Path | None = None,
    ) -> tuple[ResearchPanel, dict[str, str]]:
        """Replay frozen counts, or recompute them from checked sources when requested."""
        accessions = {event.accession_number for event in resolved.events}
        row_ids = {doc.id for doc in self.documents if doc.accession_number in accessions}
        row_ids.update(p.id for doc_id in tuple(row_ids) if (p := self.priors[doc_id]) is not None)
        row_documents = [doc for doc in self.documents if doc.id in row_ids]
        all_sources = self._source_documents()
        needed_ids = row_ids | {p.id for i in row_ids if (p := self.priors[i]) is not None}
        needed = {all_sources[i].accession_number: all_sources[i] for i in needed_ids}
        panel = self.materialize(
            row_documents,
            counts=load_hu5_risk_changes() if source_dir is None else None,
            elements=(
                _load_checked_elements(session, needed, source_dir)
                if source_dir is not None else {}
            ),
        )
        return panel, {acc: doc.company.sector or "Unknown" for acc, doc in needed.items()}

    def materialize(
        self,
        row_documents: list[Document],
        *,
        counts: dict[int, tuple[int, RiskChangeMetrics]] | None,
        elements: dict[int, list[PanelElement]],
    ) -> ResearchPanel:
        if counts is not None:
            selected = {
                doc.id: prior.id for doc in row_documents
                if (prior := self.priors[doc.id]) is not None
            }
            if {doc_id: prior for doc_id, (prior, _) in counts.items()} != selected:
                raise ValueError("Frozen HU-5 risk change filing pairs differ from the panel.")
        all_sources = self._source_documents()
        snapshot_id = _corpus_snapshot_id(list(all_sources.values()))
        rows = [
            _build_row(
                doc,
                query=self.query,
                snapshot_id=snapshot_id,
                prior=self.priors[doc.id],
                elements_by_document=elements,
                facts_by_document={},
                risk_change_metrics=(
                    counts[doc.id][1] if counts is not None and doc.id in counts else None
                ),
                panel_version=self.panel_version,
            )
            for doc in row_documents
        ]
        validate_point_in_time_rows(rows)
        return ResearchPanel(
            query=self.query,
            feature_version=self.panel_version,
            corpus_snapshot_id=snapshot_id,
            rows=rows,
        )


def _load_checked_elements(
    session: Session, needed: dict[str, Document], source_dir: Path
) -> dict[int, list[PanelElement]]:
    live = {}
    for row in session.execute(
        select(Document.id, Document.accession_number, Document.sha256_hash, Company.cik)
        .join(Company, Company.id == Document.company_id)
        .where(Document.accession_number.in_(needed))
    ):
        # The same SEC accession can be filed for multiple registrants.
        if row.cik != needed[row.accession_number].company.cik:
            continue
        if row.accession_number in live:
            raise ValueError(f"Duplicate live filing accession {row.accession_number}")
        live[row.accession_number] = row

    cached_sources: dict[int, tuple[Path, str]] = {}
    live_ids: dict[int, int] = {}
    mismatches = []
    for accession, doc in sorted(needed.items()):
        source = live.get(accession)
        if source is not None and doc.sha256_hash == source.sha256_hash:
            live_ids[doc.id] = source.id
            continue
        path = source_dir / f"{doc.sha256_hash}.htm"
        cached_sha256 = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        if cached_sha256 is not None and cached_sha256 == doc.sha256_hash:
            cached_sources[doc.id] = (path, cached_sha256)
        else:
            mismatches.append(
                FrozenHU5SourceMismatch(
                    accession,
                    doc.sha256_hash,
                    source.sha256_hash if source is not None else None,
                    cached_sha256,
                )
            )
    if mismatches:
        raise FrozenHU5SourcesUnavailableError(mismatches)

    # Live primary keys may differ after restoring a database.
    live_elements = _load_panel_elements(session, set(live_ids.values()), section="Risk Factors")
    elements = {old: live_elements.get(current, []) for old, current in live_ids.items()}
    for doc_id, (path, sha256) in cached_sources.items():
        decoded, _ = parse_sec_filing_bytes(path.read_bytes(), expected_sha256=sha256)
        elements[doc_id] = [
            PanelElement(
                document_id=doc_id,
                element_type=item.element_type,
                section=item.section,
                text=item.text,
                markdown=item.markdown,
            )
            for item in decoded
            if item.section == "Risk Factors"
        ]
    return elements
