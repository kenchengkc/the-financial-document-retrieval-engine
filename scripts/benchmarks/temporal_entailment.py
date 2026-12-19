"""Rebuild the public filing lab from the reviewed SEC excerpts."""

import argparse
import json
from pathlib import Path

from fdre.evals.temporal_entailment import build_report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Write the complete lab report as JSON")
    args = parser.parse_args()
    report = build_report()
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps({k: v for k, v in report.items() if k not in {"deals", "risk_curve"}}, indent=2)
    )


if __name__ == "__main__":
    main()
