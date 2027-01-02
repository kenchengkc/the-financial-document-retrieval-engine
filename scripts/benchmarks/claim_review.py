"""Prepare blinded filing claims or bind completed verdicts to an answer capture."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from fdre.evals.claim_review import prepare, score


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep_cmd = commands.add_parser("prepare", help="blind and deduplicate one or more captures")
    prep_cmd.add_argument("captures", type=Path, nargs="+")
    score_cmd = commands.add_parser("score", help="apply completed reviews to one capture")
    score_cmd.add_argument("capture", type=Path)
    score_cmd.add_argument("verdicts", type=Path)
    for command in (prep_cmd, score_cmd):
        command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        rows = (
            prepare(args.captures)
            if args.command == "prepare"
            else score(args.capture, args.verdicts)
        )
        # Publish a complete, owner-only file without replacing an existing review.
        with NamedTemporaryFile(dir=args.output.parent, mode="w", encoding="utf-8") as temp:
            for row in rows:
                print(json.dumps(row, ensure_ascii=False), file=temp)
            temp.flush()
            os.link(temp.name, args.output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
