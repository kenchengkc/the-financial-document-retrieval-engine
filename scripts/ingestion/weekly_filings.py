"""Read the SEC index daily. Only an approved weekly run can open the database."""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime, timedelta

from apps.api.app.db import create_db_engine
from fdre.ingestion.filing_discovery import discover_filings
from fdre.ingestion.sec_client import SECClient
from fdre.ingestion.weekly_filings import previous_weekday, weekly_import
from scripts.ingestion.ingestion_lock import serialized_ingestion


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", help="Process one weekly batch")
    args = parser.parse_args()
    now = datetime.now(UTC)
    through = previous_weekday(now.date())
    with SECClient.from_settings() as client:
        if not args.publish:
            start = through - timedelta(days=6)
            filings = discover_filings(client, filed_from=start, filed_to=through)
            print(f"SEC index {start} through {through} (reports found: {len(filings)})")
            for filing in filings:
                print(filing.filing_date, filing.ticker, filing.form_type, filing.accession_number)
            return
        if os.getenv("KEYWORD_IMPORT_MONTH") != now.strftime("%Y-%m"):
            parser.error("No keyword import budget approved for this UTC month")
        if not os.getenv("DATABASE_URL"):
            parser.error("A direct database connection is required")
        engine = create_db_engine()
        with serialized_ingestion(engine, skip_if_locked=True) as acquired:
            if not acquired:
                raise SystemExit("Another import holds the ingestion lock")
            result = weekly_import(engine, client, through=through)
        print(json.dumps(result))


if __name__ == "__main__":
    main()
