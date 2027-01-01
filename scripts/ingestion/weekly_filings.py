"""Read the SEC index daily. Only an approved weekly run can open the database."""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from alembic import command
from alembic.config import Config

from apps.api.app.db import create_db_engine
from fdre.ingestion.filing_discovery import discover_filings
from fdre.ingestion.import_budget import MONTHLY_LIMIT_CENTS, fetch_invoice, projected_spend_cents
from fdre.ingestion.sec_client import SECClient
from fdre.ingestion.weekly_filings import previous_weekday, weekly_import
from scripts.ingestion.ingestion_lock import serialized_ingestion


def _within_budget(*, verify_only: bool) -> bool:
    org_id = os.getenv("NEON_ORG_ID", "")
    api_key = os.getenv("NEON_BILLING_API_KEY", "")
    try:
        invoice = fetch_invoice(org_id=org_id, api_key=api_key)
        forecast = projected_spend_cents(invoice, now=datetime.now(UTC))
    except (httpx.HTTPError, ValueError) as error:
        # Keep the billing response and credentials out of public workflow logs.
        if not org_id or not api_key:
            reason = "Set NEON_ORG_ID and NEON_BILLING_API_KEY."
        elif isinstance(error, httpx.HTTPStatusError):
            reason = f"Neon billing returned HTTP {error.response.status_code}."
        else:
            reason = "Current Neon billing data could not be verified."
        if verify_only:
            raise SystemExit(reason) from None
        print(f"::warning::Import paused. {reason}")
        return False

    # A temporary billing failure leaves the backup free to check again.
    if not verify_only and (output := os.getenv("GITHUB_OUTPUT")):
        with Path(output).open("a") as stream:
            print("budget_checked=true", file=stream)
    if forecast > MONTHLY_LIMIT_CENTS:
        print("::warning::Import paused. Projected monthly Neon spending exceeds $10.")
        return False
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--publish", action="store_true", help="Process one weekly batch")
    mode.add_argument("--check-budget", action="store_true", help="Check Neon without importing")
    args = parser.parse_args()
    now = datetime.now(UTC)
    if args.check_budget:
        if _within_budget(verify_only=True):
            print("Neon billing verified. Forecast within budget.")
        return
    through = previous_weekday(now.date())
    if args.publish:
        if os.getenv("KEYWORD_IMPORT_MONTH") != now.strftime("%Y-%m"):
            parser.error("No keyword import budget approved for this UTC month")
        if now.weekday() != 5:
            parser.error("Weekly imports run on Saturdays in UTC")
    with SECClient.from_settings() as client:
        if not args.publish or not _within_budget(verify_only=False):
            if args.publish and (summary := os.getenv("GITHUB_STEP_SUMMARY")):
                Path(summary).write_text("Import paused by the Neon budget check. No new batch.\n")
            start = through - timedelta(days=6)
            filings = discover_filings(client, filed_from=start, filed_to=through)
            print(f"SEC index {start} through {through} (reports found: {len(filings)})")
            for filing in filings:
                print(filing.filing_date, filing.ticker, filing.form_type, filing.accession_number)
            return
        if not os.getenv("DATABASE_URL"):
            parser.error("A direct database connection is required")
        command.current(Config("alembic.ini"), check_heads=True)
        engine = create_db_engine()
        with serialized_ingestion(engine, skip_if_locked=True) as acquired:
            if not acquired:
                raise SystemExit("Another import holds the ingestion lock")
            result = weekly_import(engine, client, through=through)
        print(json.dumps(result))
        if summary := os.getenv("GITHUB_STEP_SUMMARY"):
            message = (
                "Already checked this period. No new batch."
                if result.get("status") == "already_checked"
                else f"Imported {result['added']} filings. Deferred {result['deferred']}."
            )
            Path(summary).write_text(message + "\n")
        if result.get("run_key") and (output := os.getenv("GITHUB_OUTPUT")):
            with Path(output).open("a") as stream:
                print(f"run_key={result['run_key']}", file=stream)
                print(f"started_at={now.isoformat()}", file=stream)
                print(f"completed_at={datetime.now(UTC).isoformat()}", file=stream)


if __name__ == "__main__":
    main()
