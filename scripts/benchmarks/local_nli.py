"""Run the pinned local classifier and print a summary of the paired evaluation."""

import argparse
import json
from pathlib import Path

from fdre.evals.local_nli import compare, local_predictor, summarize


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Directory of reviewed excerpts")
    parser.add_argument("--output", type=Path, required=True, help="New predictions JSONL file")
    parser.add_argument(
        "--hybrid",
        action="store_true",
        help="Compare event recognition plus date arithmetic on new buyers",
    )
    args = parser.parse_args()
    if args.output.exists():
        parser.error("The output must be a new file")
    rows = compare(args.input, local_predictor(), hybrid=args.hybrid)
    result = summarize(rows)
    with args.output.open("x", encoding="utf-8") as stream:
        for row in rows:
            stream.write(row.model_dump_json() + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
