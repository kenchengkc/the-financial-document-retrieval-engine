"""Measure how often a quarterly risk score compares different reporting intervals."""

import argparse
import json
from dataclasses import asdict

from fdre.research.filing_diffs import QUARTERLY_TOLERANCE_DAYS
from fdre.research.hu5_filing_snapshot import load_hu5_filing_snapshot, load_hu5_risk_changes
from fdre.research.hu5_quarterly import (
    QuarterlyChain,
    audit_quarterly_pairs,
    replay_hu5_risk_scores,
)


def _report(chains: list[QuarterlyChain], details: bool) -> dict[str, object]:
    flagged = [row for row in chains if row.current_outside or row.prior_outside]
    report: dict[str, object] = {
        "quarterly_chains": len(chains),
        "issuers": len({row.current.cik for row in chains}),
        "within_both": len(chains) - len(flagged),
        "outside_current": sum(row.current_outside for row in chains),
        "outside_prior": sum(row.prior_outside for row in chains),
        "outside_either": len(flagged),
        "flagged_issuers": len({row.current.cik for row in flagged}),
        "flagged_nonzero_scores": sum(row.score != 0 for row in flagged),
        "flagged_chains_with_empty_pair": sum(row.empty_comparison for row in flagged),
        "chains_with_empty_pair": sum(row.empty_comparison for row in chains),
    }
    if details:
        report["chains"] = [asdict(row) | {"score": row.score} for row in chains]
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--tolerance-days",
        type=int,
        default=QUARTERLY_TOLERANCE_DAYS,
        help="allowed distance from 365 days for the original audit (default 7)",
    )
    mode.add_argument("--compare", action="store_true", help="compare with the corrected scores")
    parser.add_argument("--details", action="store_true", help="include every chain and raw score")
    args = parser.parse_args()
    if args.tolerance_days < 0:
        parser.error("--tolerance-days cannot be negative")

    if not args.compare:
        chains = audit_quarterly_pairs(
            load_hu5_filing_snapshot(), load_hu5_risk_changes(), tolerance_days=args.tolerance_days
        )
        report = _report(chains, args.details)
    else:
        before = replay_hu5_risk_scores(baseline=True)
        after = replay_hu5_risk_scores()
        if [(e.accession_number, e.available_at) for e in before.events] != [
            (e.accession_number, e.available_at) for e in after.events
        ]:
            raise ValueError("Benchmark cohorts differ")
        report = _report(before.quarterly, args.details)
        report["panel_version"] = before.panel_version
        report["snapshot_id"] = before.snapshot_id
        report["raw_events"] = len(before.events)
        report["aligned"] = _report(after.quarterly, args.details) | {
            "panel_version": after.panel_version,
            "snapshot_id": after.snapshot_id,
            "raw_events": len(after.events),
        }
        pairs = [(a.score, b.score) for a, b in zip(before.quarterly, after.quarterly, strict=True)]
        report["changed_scores"] = sum(a != b for a, b in pairs)
        report["sign_reversals"] = sum(a * b < 0 for a, b in pairs)
    report["tolerance_days"] = args.tolerance_days
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()
