"""Measure how often a quarterly risk score compares different reporting intervals."""

import argparse
import json
from dataclasses import asdict

from fdre.research.hu5_filing_snapshot import load_hu5_filing_snapshot, load_hu5_risk_changes
from fdre.research.hu5_quarterly import audit_quarterly_pairs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tolerance-days", type=int, default=7, help="allowed distance from 365 days (default 7)"
    )
    parser.add_argument("--details", action="store_true", help="include every chain and raw score")
    args = parser.parse_args()
    if args.tolerance_days < 0:
        parser.error("--tolerance-days cannot be negative")

    chains = audit_quarterly_pairs(
        load_hu5_filing_snapshot(), load_hu5_risk_changes(), tolerance_days=args.tolerance_days
    )
    flagged = [row for row in chains if row.current_outside or row.prior_outside]
    report: dict[str, object] = {
        "tolerance_days": args.tolerance_days,
        "quarterly_chains": len(chains),
        "within_both": len(chains) - len(flagged),
        "outside_current": sum(row.current_outside for row in chains),
        "outside_prior": sum(row.prior_outside for row in chains),
        "outside_either": len(flagged),
        "flagged_issuers": len({row.current.cik for row in flagged}),
        "flagged_nonzero_scores": sum(row.score != 0 for row in flagged),
        "flagged_chains_with_empty_pair": sum(row.empty_comparison for row in flagged),
    }
    if args.details:
        report["chains"] = [asdict(row) | {"score": row.score} for row in chains]
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()
