"""Compare fixed quarterly scores against later returns using only private cached inputs."""

import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from fdre.research.hu5_quarterly_returns import paired_returns, quarterly_report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=Path("data/cache/quarterly-returns"))
    parser.add_argument("--save-pairs", action="store_true", help="Keep private first-run rows")
    args = parser.parse_args()
    rows = paired_returns(args.cache_dir)
    report = quarterly_report(rows)
    raw = "".join(json.dumps(asdict(r), sort_keys=True, allow_nan=False) + "\n" for r in rows)
    report["paired_rows_sha256"] = hashlib.sha256(raw.encode()).hexdigest()
    if args.save_pairs:
        with (args.cache_dir / "paired-returns.jsonl").open("x", encoding="utf-8") as output:
            output.write(raw)
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
