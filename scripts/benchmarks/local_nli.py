"""Run the pinned local classifier and print a summary of the paired evaluation."""

import argparse
import json
from pathlib import Path

from fdre.evals.local_nli import compare, compare_paired, local_parser, local_predictor, summarize


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Directory of reviewed excerpts")
    parser.add_argument("--output", type=Path, required=True, help="New predictions JSONL file")
    study = parser.add_mutually_exclusive_group()
    study.add_argument(
        "--hybrid",
        action="store_true",
        help="Compare event recognition plus date arithmetic on new buyers",
    )
    study.add_argument(
        "--revised",
        action="store_true",
        help="Compare revised and original hybrid on a fourth set of buyers",
    )
    study.add_argument(
        "--scoped",
        action="store_true",
        help="Compare closing clauses with the previous hybrid on new buyers",
    )
    study.add_argument(
        "--grammar",
        action="store_true",
        help="Compare grammatical role and date analysis against the current hybrid",
    )
    study.add_argument(
        "--direction",
        action="store_true",
        help="Compare the seller check with the clause-based hybrid on new buyers",
    )
    study.add_argument(
        "--payment",
        action="store_true",
        help="Compare the payment recipient check with the seller check on new buyers",
    )
    study.add_argument(
        "--transfer",
        action="store_true",
        help="Compare dated ownership transfers with the payment-aware hybrid",
    )
    study.add_argument(
        "--ownership",
        action="store_true",
        help="Compare ownership recognition with the payment-aware hybrid on a separate sample",
    )
    study.add_argument(
        "--purchase-scope",
        dest="scope",
        action="store_true",
        help="Compare purchase scope and payment dates against the dated transfer reader",
    )
    study.add_argument(
        "--transaction",
        action="store_true",
        help="Test related transactions against the purchase scope reader",
    )
    args = parser.parse_args()
    if args.output.exists():
        parser.error("The output must be a new file")
    predict = local_predictor()
    rows = (
        compare_paired(
            args.input,
            predict,
            local_parser() if args.grammar else None,
            payment=args.payment,
            transfer=args.transfer,
            ownership=args.ownership,
            scope=args.scope,
            transaction=args.transaction,
        )
        if any(
            (
                args.grammar,
                args.direction,
                args.payment,
                args.transfer,
                args.ownership,
                args.scope,
                args.transaction,
            )
        )
        else compare(
            args.input, predict, hybrid=args.hybrid, revised=args.revised, scoped=args.scoped
        )
    )
    result = summarize(rows)
    with args.output.open("x", encoding="utf-8") as stream:
        for row in rows:
            stream.write(row.model_dump_json() + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
