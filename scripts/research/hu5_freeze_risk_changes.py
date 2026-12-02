"""Rebuild the frozen HU-5 Risk Factors counts from the original source filings."""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
from pathlib import Path

from sqlalchemy.orm import Session

from apps.api.app.db import create_db_engine
from fdre.research.hu5_filing_snapshot import HU5_RISK_CHANGES_SHA256
from fdre.research.hu5_frozen_cohort import (
    FrozenHU5Panel,
    FrozenHU5SourcesUnavailableError,
    load_flagship_universe,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=Path("data/cache/hu5-filings"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    engine = create_db_engine()
    if engine.dialect.name == "postgresql":
        engine = engine.execution_options(
            isolation_level="REPEATABLE READ", postgresql_readonly=True
        )
    with Session(engine) as session:
        records, gate = load_flagship_universe(session)
        frozen = FrozenHU5Panel.load(gate)
        resolved = frozen.resolve_mapping(records, gate)
        try:
            panel, _ = frozen.build_feature_panel(session, resolved, source_dir=args.source_dir)
        except FrozenHU5SourcesUnavailableError as error:
            required = "\n".join(
                f"{item.accession_number}  {item.expected_sha256}.htm" for item in error.mismatches
            )
            parser.exit(1, f"{error}. Restore these files in {args.source_dir}\n{required}\n")

    by_accession = {doc.accession_number: doc for doc in frozen.documents}
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "document_id",
            "prior_document_id",
            "added",
            "removed",
            "current_passages",
            "previous_passages",
        ]
    )
    for row in sorted(panel.rows, key=lambda row: by_accession[row.accession_number].id):
        doc = by_accession[row.accession_number]
        prior = frozen.priors[doc.id]
        counts = (
            row.risk_added_passages,
            row.risk_removed_passages,
            row.risk_current_passages,
            row.risk_previous_passages,
        )
        if prior is None or None in counts:
            raise ValueError(
                f"Missing prior filing or Risk Factors counts for {row.accession_number}"
            )
        writer.writerow((doc.id, prior.id, *counts))
    csv_bytes = buffer.getvalue().encode("utf-8")
    digest = hashlib.sha256(csv_bytes).hexdigest()
    if digest != HU5_RISK_CHANGES_SHA256:
        parser.exit(
            1,
            f"Risk Factors counts differ: expected {HU5_RISK_CHANGES_SHA256}, got {digest}\n",
        )
    args.output.write_bytes(gzip.compress(csv_bytes, mtime=0))
    print(f"{len(panel.rows)} filing pairs, CSV SHA-256 {digest}")


if __name__ == "__main__":
    main()
