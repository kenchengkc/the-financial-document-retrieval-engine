"""Read the SEC index daily. Only an approved weekly run can open the database."""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime, timedelta

from alembic import command
from alembic.config import Config

from apps.api.app.db import create_db_engine
from fdre.ingestion.filing_discovery import discover_filings
from fdre.ingestion.import_budget import MONTHLY_LIMIT_CENTS, projected_spend_cents
from fdre.ingestion.sec_client import SECClient
from fdre.ingestion.weekly_filings import previous_weekday, weekly_import
from scripts.ingestion.ingestion_lock import serialized_ingestion


def _within_budget(now: datetime) -> bool:
    try:
        forecast = projected_spend_cents(os.getenv("NEON_BILLING_SNAPSHOT", ""), now=now)
    except ValueError:
        print("::warning::Import paused. A current Neon billing snapshot is required.")
        return False
    if forecast > MONTHLY_LIMIT_CENTS:
        print("::warning::Import paused. Projected monthly Neon spending exceeds $10.")
        return False
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", help="Process one weekly batch")
    args = parser.parse_args()
    now = datetime.now(UTC)
    through = previous_weekday(now.date())
    if args.publish:
        if os.getenv("KEYWORD_IMPORT_MONTH") != now.strftime("%Y-%m"):
            parser.error("No keyword import budget approved for this UTC month")
        if now.weekday() != 5:
            parser.error("Weekly imports run on Saturdays in UTC")
    with SECClient.from_settings() as client:
        if not args.publish or not _within_budget(now):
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


if __name__ == "__main__":
    main()
