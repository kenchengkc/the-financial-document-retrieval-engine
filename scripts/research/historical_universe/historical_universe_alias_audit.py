"""Emit deterministic HU2-R1 cross-source issuer-alias evidence as a sidecar artifact."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from fdre.research.historical_universe.audit_cli import (
    AuditInputs,
    add_source_arguments,
    load_audit_inputs,
)
from fdre.research.historical_universe.identity import (
    derive_cross_source_issuer_aliases,
)

_SCHEMA_VERSION = "fdre-hu2-cross-source-issuer-alias-audit-v1"


def build_alias_report(
    *,
    inputs: AuditInputs,
    snp_history_ref: str | None,
    wikipedia_revision: str | None,
) -> dict[str, object]:
    aliases = derive_cross_source_issuer_aliases(
        inputs.evidence,
        sec_index=inputs.issuer_index,
    )
    aliases_by_name = Counter(alias.normalized_name for alias in aliases)
    return {
        "schema_version": _SCHEMA_VERSION,
        "observed_at": inputs.observed_at.isoformat(),
        "snp_history_ref": snp_history_ref,
        "wikipedia_revision": wikipedia_revision,
        "membership_evidence_count": len(inputs.evidence),
        "sec_name_evidence_count": inputs.issuer_evidence_count,
        "derived_alias_evidence_count": len(aliases),
        "derived_alias_name_count": len(aliases_by_name),
        "repeated_alias_name_count": sum(count > 1 for count in aliases_by_name.values()),
        "derivation_rule": (
            "One-hop only: exact same universe/date/event-type/symbol across independent "
            "sources; at least one peer must resolve uniquely through the pinned SEC cumulative "
            "CIK lookup; conflicting CIK derivations are discarded; no fuzzy matching."
        ),
        "aliases": [alias.as_dict() for alias in aliases],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Emit the HU2-R1 issuer-alias audit artifact.")
    add_source_arguments(parser)
    parser.add_argument("--output", required=True, type=Path)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    report = build_alias_report(
        inputs=load_audit_inputs(args),
        snp_history_ref=args.snp_history_ref,
        wikipedia_revision=args.wikipedia_revision,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
