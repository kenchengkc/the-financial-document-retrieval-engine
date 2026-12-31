"""Prepare frozen risk scores or evaluate them on a separate offline price cache."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from fdre.evals.local_nli import MODEL, REVISION, local_predictor
from fdre.research.hu5_risk_content import HYPOTHESIS, prepare_disclosures

RESULTS = Path("data/evals/results/hu5-risk-content-v1")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--volatility", action="store_true", help="Measure daily issuer volatility")
    mode.add_argument("--prepare-from", type=Path, help="Directory of hash-named SEC documents")
    parser.add_argument("--predictions", type=Path, default=RESULTS / "predictions.json")
    parser.add_argument("--cache-dir", type=Path, default=Path("data/cache/risk-content"))
    parser.add_argument("--save-pairs", action="store_true", help="Keep private first-run rows")
    args = parser.parse_args()
    if args.prepare_from:
        if args.predictions.exists():
            parser.error("Choose a new path for --predictions")
        scores, missing, unchanged = prepare_disclosures(args.prepare_from, local_predictor())
        payload = {
            "model": MODEL,
            "revision": REVISION,
            "hypothesis": HYPOTHESIS,
            "missing_section": missing,
            "no_new_sentences": unchanged,
            "scores": [asdict(row) for row in scores],
        }
        with args.predictions.open("x", encoding="utf-8") as output:
            print(json.dumps(payload, sort_keys=True, indent=2, allow_nan=False), file=output)
        return

    from fdre.research.hu5_content_returns import evaluate_content

    report = evaluate_content(
        args.predictions, args.cache_dir, save_pairs=args.save_pairs, volatility=args.volatility
    )
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
