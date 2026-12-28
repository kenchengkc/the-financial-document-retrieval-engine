"""Shared source flags and local inputs for read-only S&P 500 audits."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from fdre.research.historical_universe.evidence import MembershipEvidence
from fdre.research.historical_universe.identity import SecCikLookupAdapter, SecCikNameIndex
from fdre.research.historical_universe.sources import load_sp500_evidence


@dataclass(frozen=True, slots=True)
class AuditInputs:
    observed_at: datetime
    evidence: tuple[MembershipEvidence, ...]
    issuer_index: SecCikNameIndex
    issuer_evidence_count: int


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise argparse.ArgumentTypeError("timestamp must include a timezone offset")
    return parsed


def add_source_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--snp-history", required=True, type=Path)
    parser.add_argument("--wikipedia-html", required=True, type=Path)
    parser.add_argument("--sec-cik-lookup", required=True, type=Path)
    parser.add_argument("--observed-at", type=_parse_timestamp)
    parser.add_argument("--snp-history-ref")
    parser.add_argument("--wikipedia-revision")


def load_audit_inputs(args: argparse.Namespace) -> AuditInputs:
    """Read both membership sources and only the SEC names observed in those records."""
    observed_at = args.observed_at or datetime.now(UTC)
    evidence = load_sp500_evidence(
        snp_history=args.snp_history,
        wikipedia_html=args.wikipedia_html,
        observed_at=observed_at,
        snp_history_ref=args.snp_history_ref,
        wikipedia_revision=args.wikipedia_revision,
    )
    issuers = SecCikLookupAdapter().load(
        args.sec_cik_lookup,
        observed_at=observed_at,
        restrict_to_names=(record.raw_name for record in evidence if record.raw_name),
    )
    return AuditInputs(observed_at, evidence, SecCikNameIndex(issuers), len(issuers))
