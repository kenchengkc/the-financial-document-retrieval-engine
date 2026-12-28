"""Measure exact ticker-interval lineage resolution against production HU-2 evidence."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.app.db import create_db_engine
from apps.api.app.models.companies import Company
from fdre.research.historical_universe import SecurityIdentityRecord
from fdre.research.historical_universe.audit_cli import (
    add_source_arguments,
    load_audit_inputs,
)
from fdre.research.historical_universe.evidence import MembershipEvidence
from fdre.research.historical_universe.identity import (
    SecCikNameIndex,
    StableSecurityRecord,
    load_identity_records,
    load_stable_securities,
    normalize_cik,
)
from fdre.research.historical_universe.lineage import (
    TickerMembershipLineageAdapter,
    resolve_evidence_via_ticker_lineage,
)
from fdre.research.historical_universe.pipeline import run_hu2_reconstruction

_SCHEMA_VERSION = "fdre-hu2-ticker-lineage-audit-v1"
_TARGET_START = date(2010, 1, 1)


def build_lineage_audit(
    *,
    evidence: tuple[MembershipEvidence, ...],
    lineages_path: Path,
    lineages_ref: str,
    sec_index: SecCikNameIndex,
    identities: tuple[SecurityIdentityRecord, ...],
    securities: tuple[StableSecurityRecord, ...],
    existing_company_ciks: set[str],
) -> dict[str, object]:
    lineages = TickerMembershipLineageAdapter(source_ref=lineages_ref).load(lineages_path)
    baseline = run_hu2_reconstruction(
        evidence,
        identities=identities,
        issuer_index=sec_index,
        securities=securities,
    )
    lineage_resolutions = resolve_evidence_via_ticker_lineage(
        evidence,
        lineages=lineages,
        sec_index=sec_index,
        current_identities=identities,
    )
    baseline_by_id = {
        resolution.evidence_id: resolution for resolution in baseline.resolutions
    }
    lineage_by_id = {resolution.evidence_id: resolution for resolution in lineage_resolutions}

    target = tuple(record for record in evidence if record.effective_at >= _TARGET_START)
    counters: Counter[str] = Counter()
    projected_ciks: set[str] = set()
    projected_lineages: set[str] = set()
    projected_missing_company_ciks: set[str] = set()
    residual: list[dict[str, object]] = []
    for record in target:
        base = baseline_by_id[record.evidence_id]
        lineage = lineage_by_id[record.evidence_id]
        if base.status == "resolved":
            counters["baseline_resolved"] += 1
            counters["projected_resolved"] += 1
            continue
        if lineage.status == "resolved" and lineage.cik is not None:
            counters["lineage_recovered"] += 1
            counters["projected_resolved"] += 1
            projected_ciks.add(lineage.cik)
            if lineage.lineage_id is not None:
                projected_lineages.add(lineage.lineage_id)
            if lineage.cik not in existing_company_ciks:
                projected_missing_company_ciks.add(lineage.cik)
            continue
        counters[f"lineage_{lineage.status}"] += 1
        residual.append(
            {
                "evidence_id": record.evidence_id,
                "effective_at": record.effective_at.isoformat(),
                "event_type": record.event_type,
                "raw_symbol": record.raw_symbol,
                "raw_name": record.raw_name,
                "baseline_status": base.status,
                "baseline_reason": base.reason,
                "lineage_status": lineage.status,
                "lineage_reason": lineage.reason,
                "lineage_candidate_ciks": list(lineage.candidate_ciks),
            }
        )

    target_count = len(target)
    projected_resolved = counters["projected_resolved"]
    return {
        "schema_version": _SCHEMA_VERSION,
        "target_start": _TARGET_START.isoformat(),
        "target_evidence_count": target_count,
        "ticker_lineage_interval_count": len(lineages),
        "baseline_resolved_count": counters["baseline_resolved"],
        "lineage_recovered_count": counters["lineage_recovered"],
        "projected_resolved_count": projected_resolved,
        "projected_resolution_rate": round(
            projected_resolved / target_count if target_count else 0.0,
            6,
        ),
        "projected_unique_cik_count": len(projected_ciks),
        "projected_unique_lineage_count": len(projected_lineages),
        "projected_missing_company_cik_count": len(projected_missing_company_ciks),
        "lineage_status_counts_for_baseline_failures": {
            key.removeprefix("lineage_"): value
            for key, value in sorted(counters.items())
            if key.startswith("lineage_") and key != "lineage_recovered"
        },
        "residual_count": len(residual),
        "residual": residual,
        "interpretation": (
            "Projected resolution counts a row only when the existing HU-2 resolver already "
            "resolves it or the independent complete-history source maps the exact raw event "
            "boundary to one ticker interval whose SEC/R1/current-identity CIK support is unique. "
            "It assumes a dedicated provisional stable security can be created for each newly "
            "supported historical interval; no historical write is performed by this audit."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure HU-2 ticker-lineage recovery.")
    parser.add_argument("--database-url", required=True)
    add_source_arguments(parser)
    parser.add_argument("--ticker-lineages", required=True, type=Path)
    parser.add_argument("--ticker-lineages-ref", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    inputs = load_audit_inputs(args)
    engine = create_db_engine(args.database_url)
    try:
        with Session(engine) as session:
            identities = load_identity_records(session)
            securities = load_stable_securities(session)
            company_ciks = {
                normalize_cik(cik) for cik in session.scalars(select(Company.cik))
            }
    finally:
        engine.dispose()
    report = build_lineage_audit(
        evidence=inputs.evidence,
        lineages_path=args.ticker_lineages,
        lineages_ref=args.ticker_lineages_ref,
        sec_index=inputs.issuer_index,
        identities=identities,
        securities=securities,
        existing_company_ciks=company_ciks,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
