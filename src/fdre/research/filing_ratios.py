"""As-filed calculations with verifiable, accession-specific inline XBRL inputs."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Literal

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from apps.api.app.models import Document
from fdre.ingestion.sec_client import build_primary_document_url
from fdre.parsing.ratio_cells import (
    ASSETS,
    CONTRACT_REVENUE,
    INCOME,
    LIABILITIES,
    REVENUE,
    STATEMENT_ANCHORS,
    TOTAL_REVENUE,
    RatioCell,
    read_ratio_cells,
)
from fdre.parsing.sec_provenance import SEC_PARSE_PROVENANCE_KEY, parse_provenance_from_metadata
from fdre.retrieval.scope import document_is_retrieval_indexable

RatioMetric = Literal["current_ratio", "operating_margin"]
_KEY = "ratio_cells_v1"
ACCESSION = r"^[0-9]{10}-[0-9]{2}-[0-9]{6}$"


class FilingSource(BaseModel):
    cik: str
    accession_number: str
    form_type: str
    period_end: date
    source_url: str
    raw_sha256: str


class RatioCalculation(FilingSource):
    metric: RatioMetric
    available_at: datetime
    period_start: date | None
    numerator: RatioCell
    denominator: RatioCell
    statement_anchor: RatioCell | None
    value: Decimal
    unit: Literal["percent", "multiple"]


class RatioResult(BaseModel):
    reason: (
        Literal[
            "filing_unavailable",
            "unverified_source",
            "missing_inputs",
            "conflicting_inputs",
            "invalid_denominator",
        ]
        | None
    ) = None
    calculation: RatioCalculation | None = None


def _source(doc: Document) -> FilingSource | None:
    url = doc.primary_document_url or ""
    filename = url.rsplit("/", 1)[-1]
    cik = doc.company.cik
    if SEC_PARSE_PROVENANCE_KEY in (doc.metadata_json or {}):
        try:
            parsed = parse_provenance_from_metadata(doc.metadata_json)
        except ValidationError:
            return None
        if not parsed or parsed.raw_sha256 != doc.sha256_hash or parsed.source_url != url:
            return None
    if (
        doc.source_type != "sec"
        or not document_is_retrieval_indexable(doc)
        or doc.is_amendment
        or doc.form_type not in {"10-K", "10-Q"}
        or not doc.period_end_date
        or not doc.sha256_hash
        or not re.fullmatch(r"[0-9a-f]{64}", doc.sha256_hash)
        or not re.fullmatch(ACCESSION, doc.accession_number)
        or not re.fullmatch("[0-9]{1,10}", cik)
        or not re.fullmatch(r"[A-Za-z0-9._-]+\.html?", filename, re.I)
        or url != build_primary_document_url(cik, doc.accession_number, filename)
    ):
        return None
    return FilingSource(
        cik=cik.zfill(10),
        accession_number=doc.accession_number,
        form_type=doc.form_type,
        period_end=doc.period_end_date,
        source_url=url,
        raw_sha256=doc.sha256_hash,
    )


def _digest(source: FilingSource, cells: object) -> str:
    payload = [source.model_dump(mode="json"), cells]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def index_ratio_cells(doc: Document, raw: bytes) -> bool:
    """Keep the projection outside the versioned text parser and its replay digest."""
    metadata = dict(doc.metadata_json or {})
    metadata.pop(_KEY, None)
    source = _source(doc)
    if source and source.raw_sha256 == hashlib.sha256(raw).hexdigest():
        cells = read_ratio_cells(raw, cik=source.cik, end=source.period_end)
        rows = [cell.model_dump(mode="json") for cell in cells]
        metadata[_KEY] = {
            "source": source.model_dump(mode="json"),
            "cells": rows,
            "sha256": _digest(source, rows),
        }
    doc.metadata_json = metadata
    return _KEY in metadata


def _utc(value: datetime) -> datetime:
    # SQLite drops the timezone from UTC columns. API inputs must always carry one.
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def _income_statement(
    cells: list[RatioCell], source: FilingSource
) -> tuple[list[RatioCell], list[RatioCell], dict[tuple[int, str], RatioCell]]:
    # Exclude segment and adjusted figures from all three statement roles.
    low, high = (350, 375) if source.form_type == "10-K" else (80, 100)
    period = [
        c
        for c in cells
        if c.period_start is not None
        and low <= (source.period_end - c.period_start).days + 1 <= high
        and not re.search(r"\b(segments?|adjusted|non[- \u2010-\u2014]?gaap)\b", c.label, re.I)
    ]
    # A segment schedule can report undimensioned OperatingIncomeLoss too.
    anchors = {(c.table, c.context_id): c for c in period if c.concept in STATEMENT_ANCHORS}
    income = [c for c in period if c.concept == INCOME and (c.table, c.context_id) in anchors]
    statements = {(c.table, c.context_id) for c in income}
    # Mixed revenue streams can make customer contracts just one component.
    totals = {
        c.period_start
        for c in period
        if c.concept in TOTAL_REVENUE and (c.table, c.context_id) in statements
    }
    revenue = [
        c
        for c in period
        if c.concept in REVENUE
        and (c.concept not in CONTRACT_REVENUE or c.period_start not in totals)
    ]
    return income, revenue, anchors


def _consistent_inputs(cells: list[RatioCell]) -> list[RatioCell]:
    """Keep the most precise copies of a rounded fact. XBRL OIM §6.2.1."""
    if len({c.amount for c in cells}) <= 1:
        return cells
    if len({(c.namespace, c.concept, c.context_id) for c in cells}) != 1:
        return []

    levels: dict[int, Decimal] = {}
    for cell in cells:
        d = cell.decimals
        if d is None or levels.setdefault(d, cell.amount) != cell.amount:
            return []
    # Decimals describes accuracy in dollars after applying the display scale.
    # Test all intervals together. Agreement with one coarse copy is insufficient.
    with localcontext() as ctx:
        ctx.prec = 128
        bounds = [(value, Decimal(5).scaleb(-d - 1)) for d, value in levels.items()]
        if max(x - half for x, half in bounds) > min(x + half for x, half in bounds):
            return []
    finest = max(levels)
    return [c for c in cells if c.decimals == finest]


def calculate_ratio(doc: Document, metric: RatioMetric, as_of: datetime) -> RatioResult:
    if as_of.utcoffset() is None:
        raise ValueError("as_of must include a UTC offset")
    if not doc.accepted_at or not doc.available_at:
        return RatioResult(reason="filing_unavailable")
    available = max(_utc(doc.accepted_at), _utc(doc.available_at))
    if available > as_of or (doc.period_end_date and doc.period_end_date > available.date()):
        return RatioResult(reason="filing_unavailable")
    source = _source(doc)
    record = (doc.metadata_json or {}).get(_KEY)
    if (
        source is None
        or not isinstance(record, dict)
        or record.get("source") != source.model_dump(mode="json")
        or not isinstance(record.get("cells"), list)
        or record.get("sha256") != _digest(source, record["cells"])
    ):
        return RatioResult(reason="unverified_source")
    try:
        cells = [RatioCell.model_validate(row) for row in record["cells"]]
    except ValidationError:
        return RatioResult(reason="unverified_source")

    margin = metric == "operating_margin"
    if margin:
        numerators, denominators, anchors = _income_statement(cells, source)
    else:
        numerators = [c for c in cells if c.concept == ASSETS]
        denominators = [c for c in cells if c.concept == LIABILITIES]
    if not numerators or not denominators:
        return RatioResult(reason="missing_inputs")
    numerators = _consistent_inputs(numerators)
    denominators = _consistent_inputs(denominators)
    if (
        not numerators
        or not denominators
        or len({c.period_start for c in numerators + denominators}) != 1
    ):
        return RatioResult(reason="conflicting_inputs")
    anchor: RatioCell | None = None
    if margin:
        # An earlier summary may repeat income without reporting revenue.
        by_statement: dict[tuple[int, str], RatioCell] = {}
        for cell in denominators:
            by_statement.setdefault((cell.table, cell.context_id), cell)
        for top in numerators:
            key = (top.table, top.context_id)
            if key in by_statement:
                bottom, anchor = by_statement[key], anchors[key]
                break
        else:
            return RatioResult(reason="missing_inputs")
    else:
        top, bottom = numerators[0], denominators[0]
    if top.fact_id == bottom.fact_id:
        return RatioResult(reason="unverified_source")
    if bottom.amount <= 0:
        return RatioResult(reason="invalid_denominator")
    with localcontext() as ctx:
        ctx.prec = 128
        value = (top.amount * (100 if margin else 1) / bottom.amount).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_EVEN
        )
    return RatioResult(
        calculation=RatioCalculation(
            **source.model_dump(),
            metric=metric,
            available_at=available,
            period_start=top.period_start,
            numerator=top,
            denominator=bottom,
            statement_anchor=anchor,
            value=value,
            unit="percent" if margin else "multiple",
        )
    )


def query_ratio(
    session: Session, accession_number: str, metric: RatioMetric, as_of: datetime
) -> RatioResult:
    documents = session.scalars(
        select(Document)
        .options(joinedload(Document.company))
        .where(Document.accession_number == accession_number)
        .limit(2)
    ).all()
    if len(documents) != 1:
        return RatioResult(reason="filing_unavailable")
    return calculate_ratio(documents[0], metric, as_of)
