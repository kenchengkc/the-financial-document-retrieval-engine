"""Report on one completed import without running ingestion or indexing."""

import argparse
import os
from datetime import UTC, datetime
from pathlib import Path

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from apps.api.app.db import create_db_engine
from fdre.ingestion.filing_verification import VerificationError, inspect_import, search_ranks
from fdre.ingestion.import_budget import (
    MONTHLY_LIMIT_CENTS,
    fetch_invoice,
    measure_import_usage,
    projected_spend_cents,
)


def _report(message: str) -> None:
    print(message)
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a") as stream:
            print(message, file=stream)


def _usage() -> None:
    org_id = os.environ["NEON_ORG_ID"]
    key = os.environ["NEON_BILLING_API_KEY"]
    _report(
        measure_import_usage(
            org_id=org_id,
            project_id=os.environ["NEON_PROJECT_ID"],
            api_key=key,
            started_at=datetime.fromisoformat(os.environ["IMPORT_STARTED_AT"]),
            completed_at=datetime.fromisoformat(os.environ["IMPORT_COMPLETED_AT"]),
        )
    )
    invoice = fetch_invoice(org_id=org_id, api_key=key)
    forecast = projected_spend_cents(invoice, now=datetime.now(UTC))
    status = "exceeds" if forecast > MONTHLY_LIMIT_CENTS else "is within"
    _report(f"The monthly forecast, including today's Saturday reserve, {status} $10.")


def _search() -> None:
    if os.getenv("VOYAGE_API_KEY") or os.getenv("PAID_EMBEDDING_INDEXING_ENABLED") != "false":
        raise VerificationError("Verification requires paid indexing off and no Voyage key.")
    with Session(create_db_engine(os.environ["DATABASE_URL"])) as session:
        session.execute(text("SET TRANSACTION READ ONLY"))
        session.execute(text("SET LOCAL statement_timeout = '15s'"))
        batch = inspect_import(session, os.environ["IMPORT_RUN_KEY"])

    _report(
        "### Keyword coverage and indexing\n\n"
        f"All {batch.documents} new filings have keyword entries for all {batch.passages:,} "
        "passages. The import recorded zero embeddings and zero provider cost. "
        "No embeddings were stored for these filings or reported by overlapping runs.\n\n"
        "### Live results\n\n"
        "Search uses the ticker and checks eight passages. Screen checks six issuers. "
        "These requests may use query embeddings.\n"
    )
    passed = True
    with httpx.Client(timeout=25) as client:
        for sample in batch.samples:
            search, screen = search_ranks(client, sample)
            _report(
                f"- [{sample.ticker} {sample.form} {sample.accession}]({sample.url}) "
                f"available {sample.available_at:%Y-%m-%d}. “{sample.phrase}” — "
                f"Search {search or 'miss'}, Screen {screen or 'miss'}."
            )
            if search is None or screen is None:
                passed = False
    if not passed:
        raise VerificationError("A sample filing was missing from the expected results.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=("usage", "search"))
    args = parser.parse_args()
    try:
        if args.check == "usage":
            _usage()
        else:
            _search()
        return
    except VerificationError as error:
        reason = str(error)
    except Exception as error:
        # Provider responses and database errors can contain credentials or private data.
        reason = f"Could not verify {args.check} ({type(error).__name__})."
    _report(f"**Verification failed.** {reason}")
    raise SystemExit(1)


if __name__ == "__main__":
    main()
