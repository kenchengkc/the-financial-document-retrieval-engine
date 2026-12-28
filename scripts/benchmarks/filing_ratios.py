"""Check calculations against byte-pinned filings from a directory or the SEC."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from contextlib import nullcontext
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path
from typing import cast

from lxml import etree

from apps.api.app.models import Company, Document
from fdre.ingestion.sec_client import SECClient, build_primary_document_url
from fdre.parsing.ratio_cells import ASSETS, INCOME, LIABILITIES, REVENUE, RatioCell
from fdre.research.filing_ratios import (
    RatioCalculation,
    RatioMetric,
    calculate_ratio,
    index_ratio_cells,
)
from fdre.retrieval.bm25 import bm25_rank

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "data/evals/filing_ratios.csv"
EXAMPLES = ROOT / "apps/web/app/lab/ratios/examples.json"
TERMS = {
    "current_ratio": "current assets current liabilities",
    "operating_margin": "operating income revenue",
}
Case = dict[str, str]


def _static_bytes(row: Case, raw: bytes) -> bytes:
    # A changing SEC script URL is outside the pinned statement. Never run it.
    if hashlib.sha256(raw).hexdigest() == row["sha256"]:
        return raw
    static = re.sub(rb'<script type="text/javascript"  src="[^"]+"></script>(?=</body>)', b"", raw)
    if hashlib.sha256(static).hexdigest() != row["sha256"]:
        raise ValueError(f"Unexpected bytes for {row['accession']}")
    return static


def _url(row: Case) -> str:
    return build_primary_document_url(row["cik"], row["accession"], row["filename"])


def _document(row: Case, raw: bytes) -> Document:
    raw = _static_bytes(row, raw)
    at = datetime.fromisoformat(row["available_at"])
    doc = Document(
        company=Company(cik=row["cik"], ticker=row["ticker"], name=row["ticker"]),
        source_type="sec",
        form_type=row["form"],
        is_amendment=False,
        period_end_date=date.fromisoformat(row["period_end"]),
        available_at=at,
        accepted_at=at,
        accession_number=row["accession"],
        primary_document_url=_url(row),
        sha256_hash=row["sha256"],
    )
    index_ratio_cells(doc, raw)
    return doc


def _first_pair(doc: Document, metric: str) -> tuple[RatioCell, RatioCell] | None:
    """Same consolidated USD cells and end date. First match, ignoring duration."""
    record = (doc.metadata_json or {}).get("ratio_cells_v1", {})
    cells = [RatioCell.model_validate(r) for r in record.get("cells", [])]
    margin = metric == "operating_margin"
    numerator = next((c for c in cells if c.concept == (INCOME if margin else ASSETS)), None)
    denominator = next(
        (c for c in cells if c.concept in (REVENUE if margin else (LIABILITIES,))), None
    )
    if numerator is None or denominator is None or denominator.amount <= 0:
        return None
    return numerator, denominator


def _amount(row: Case, side: str) -> Decimal:
    return Decimal(row[side]).scaleb(int(row["usd_scale"]))


def _inputs(row: Case, top: RatioCell, bottom: RatioCell) -> bool:
    start = date.fromisoformat(row["period_start"]) if row["period_start"] else None
    return all(
        cell.amount == _amount(row, side)
        and cell.period_start == start
        and cell.fact_id in row[f"{side}_id"].split("|")
        for side, cell in (("numerator", top), ("denominator", bottom))
    )


def _correct(row: Case, result: RatioCalculation) -> bool:
    margin = row["metric"] == "operating_margin"
    expected = _amount(row, "numerator") * (100 if margin else 1) / _amount(row, "denominator")
    return (
        _inputs(row, result.numerator, result.denominator)
        and result.accession_number == row["accession"]
        and result.raw_sha256 == row["sha256"]
        and result.cik == row["cik"].zfill(10)
        and result.period_end.isoformat() == row["period_end"]
        and result.period_start == result.numerator.period_start
        and result.metric == row["metric"]
        and result.unit == ("percent" if margin else "multiple")
        and result.value == expected.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    )


def _tables(raw: bytes) -> tuple[list[str], list[set[str]]]:
    tables = etree.HTML(raw).xpath("//body//table[not(ancestor::table)]")
    return (
        [" ".join(table.itertext()) for table in tables],
        [set(table.xpath(".//@id", smart_strings=False)) for table in tables],
    )


def _covered(row: Case, texts: list[str], ids: list[set[str]], query: str) -> bool:
    top = bm25_rank(query, texts)[:5]
    found = set().union(*(ids[i] for i in top))
    return int(row["alternate"] or 0) - 1 in top or all(
        found.intersection(row[side + "_id"].split("|")) for side in ("numerator", "denominator")
    )


def evaluate(source: Path | SECClient, split: str, *, check_examples: bool = False) -> Counter[str]:
    filings: dict[str, list[Case]] = defaultdict(list)
    with CASES.open() as fp:
        for row in csv.DictReader(fp):
            if row["split"] == split:
                filings[row["accession"]].append(row)
    if not filings:
        raise ValueError(f"No cases in {split}")
    stats = Counter(filings=len(filings))
    answers: dict[tuple[str, str], RatioCalculation] = {}
    for accession, rows in filings.items():
        raw = (
            (source / rows[0]["fixture"]).read_bytes()
            if isinstance(source, Path)
            else source.get_bytes(_url(rows[0]))
        )
        doc = _document(rows[0], raw)
        texts, ids = _tables(raw)
        for row in rows:
            metric = cast(RatioMetric, row["metric"])
            if metric not in TERMS or row["expected"] not in {"answer", "abstain"}:
                raise ValueError(row)
            at = datetime.fromisoformat(row["available_at"])
            early = calculate_ratio(doc, metric, at - timedelta(seconds=1))
            stats["early_abstain"] += int(
                early.reason == "filing_unavailable" and early.calculation is None
            )
            stats["cases"] += 1
            pair = _first_pair(doc, metric)
            result = calculate_ratio(doc, metric, at)
            answer = result.calculation
            if row["expected"] == "abstain":
                stats["unsupported"] += 1
                stats["first_abstain"] += int(pair is None)
                stats["abstain"] += int(answer is None and result.reason == "missing_inputs")
                if answer or result.reason != "missing_inputs":
                    print("Unexpected outcome", accession, metric, result.reason)
                continue
            stats["answerable"] += 1
            name = _covered(row, texts, ids, metric.replace("_", " "))
            terms = _covered(row, texts, ids, TERMS[metric])
            stats["name_at_5"] += int(name)
            stats["terms_at_5"] += int(terms)
            if name != terms:
                print("Term query", "won" if terms else "lost", accession, metric)
            stats["first_pair"] += int(pair is not None and _inputs(row, *pair))
            if pair is None or not _inputs(row, *pair):
                print("First pair missed", accession, metric)
            stats["answered"] += int(answer is not None)
            if answer and _correct(row, answer):
                stats["grounded"] += 1
                answers[accession, metric] = answer
            else:
                print("Grounded miss", accession, metric, result.reason)
    if check_examples:
        for example in json.loads(EXAMPLES.read_text()):
            example.pop("company")
            key = example["accession_number"], example["metric"]
            if answers[key].model_dump(mode="json") != example:
                raise ValueError(f"Stale web example {key}")
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--html", type=Path, help="Offline fixture root")
    inputs.add_argument("--sec", action="store_true", help="Use the SEC client and its local cache")
    parser.add_argument(
        "--split",
        choices=["development", "external", "quarterly", "confirmation", "all"],
        default="all",
    )
    args = parser.parse_args()
    splits = (
        ("development", "external", "quarterly", "confirmation")
        if args.split == "all"
        else (args.split,)
    )
    with SECClient.from_settings() if args.sec else nullcontext(args.html) as source:
        for split in splits:
            scores = evaluate(source, split, check_examples=split == "development")
            print(split, json.dumps(scores, sort_keys=True))


if __name__ == "__main__":
    main()
