"""Read a narrow subset of SEC inline XBRL. Never infer scope from table headings."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date
from decimal import Decimal
from typing import Any

from lxml import etree
from pydantic import BaseModel, Field, field_serializer

ASSETS = "AssetsCurrent"
LIABILITIES = "LiabilitiesCurrent"
INCOME = "OperatingIncomeLoss"
TOTAL_REVENUE = {"Revenues", "RegulatedAndUnregulatedOperatingRevenue"}
CONTRACT_REVENUE = {
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
}
REVENUE = TOTAL_REVENUE | CONTRACT_REVENUE | {"SalesRevenueNet"}
STATEMENT_ANCHORS = {"NetIncomeLoss", "ProfitLoss", "IncomeTaxExpenseBenefit"}
_CONCEPTS = {ASSETS, LIABILITIES, INCOME, *REVENUE, *STATEMENT_ANCHORS}
_X = "{http://www.xbrl.org/2003/instance}"
_IX = "{http://www.xbrl.org/2013/inlineXBRL}"
_HTML = "{http://www.w3.org/1999/xhtml}"
_TRANSFORMS = {
    "http://www.xbrl.org/inlineXBRL/transformation/2020-02-12",
    "http://www.xbrl.org/inlineXBRL/transformation/2022-02-16",
}
_AMOUNT = re.compile(r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?")


class RatioCell(BaseModel):
    """One visible USD fact. Amount is signed and in dollars, not display units."""

    fact_id: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9._-]*$", max_length=128)
    table: int = Field(gt=0)
    context_id: str
    namespace: str
    concept: str
    period_start: date | None
    label: str
    displayed: str
    scale: int = Field(ge=-12, le=12)
    decimals: int | None = Field(ge=-12, le=12)
    amount: Decimal = Field(max_digits=72, decimal_places=36)

    @field_serializer("amount", when_used="json")
    def dollar_string(self, amount: Decimal) -> str:
        return format(amount, "f")


def _qname(node: Any, name: str) -> tuple[str, str]:
    prefix, _, local = name.partition(":")
    return node.nsmap.get(prefix, ""), local


def _contexts(root: Any, cik: str, end: date) -> dict[str, date | None]:
    """Include every duration ending at the report date, including year to date."""
    result: dict[str, date | None] = {}
    for node in root.iter(_X + "context"):
        identifier = node.find(_X + "entity/" + _X + "identifier")
        if (
            identifier is None
            or identifier.get("scheme") != "http://www.sec.gov/CIK"
            or (identifier.text or "").strip().zfill(10) != cik
            or node.find(".//" + _X + "segment") is not None
            or node.find(_X + "scenario") is not None
        ):
            continue
        key = node.get("id")
        period = node.find(_X + "period")
        if not key or period is None:
            continue
        if len(period) == 1 and period.findtext(_X + "instant") == end.isoformat():
            result[key] = None
        elif len(period) == 2 and period.findtext(_X + "endDate") == end.isoformat():
            try:
                start = date.fromisoformat(period.findtext(_X + "startDate") or "")
            except ValueError:
                continue
            if start <= end:
                result[key] = start
    return result


def _visible_row(node: Any, concept: str) -> str | None:
    row = None
    for parent in (node, *node.iterancestors()):
        style = re.sub(r"\s", "", parent.get("style", "").lower())
        if (
            parent.tag == _IX + "hidden"
            or parent.get("hidden") is not None
            or parent.get("aria-hidden") == "true"
            or "display:none" in style
            or "visibility:hidden" in style
        ):
            return None
        if row is None and parent.tag == _HTML + "tr":
            row = parent
    if row is None or next(node.iterancestors(_HTML + "td"), None) is None:
        return None
    for cell in row.iterchildren(_HTML + "td", _HTML + "th"):
        label = " ".join("".join(cell.itertext()).split())
        if label:
            # Some subtotal rows have no visible label.
            return label[:200] if any(c.isalpha() for c in label) else concept
    return None


def _amount(node: Any, displayed: str, scale: int) -> Decimal | None:
    if node.get("{http://www.w3.org/2001/XMLSchema-instance}nil") not in (None, "false", "0"):
        return None
    if node.get("sign") not in (None, "-") or not -12 <= scale <= 12:
        return None
    if node.get("format"):
        ns, transform = _qname(node, node.get("format"))
        if ns not in _TRANSFORMS:
            return None
        if transform == "fixed-zero":
            return Decimal(0) if displayed in {"0", "-", "\u2013", "\u2014", "\u2212"} else None
        if transform != "num-dot-decimal":
            return None
    elif "," in displayed:
        return None
    digits = displayed.replace(",", "")
    if len(digits) > 24 or not _AMOUNT.fullmatch(displayed):
        return None
    return Decimal(f"{node.get('sign', '')}{digits}e{scale}")


def _inline_root(raw: bytes) -> Any:
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    try:
        root = etree.fromstring(raw, parser)
    except etree.XMLSyntaxError:
        return None
    return None if root.getroottree().docinfo.doctype else root


def matches_filing_cover(raw: bytes, *, cik: str, form_type: str, end: date) -> bool:
    """Verify the form and issuer against a single consolidated reporting period."""
    root = _inline_root(raw)
    if root is None or root.tag != _HTML + "html":
        return False
    contexts = _contexts(root, cik, end)
    ids = Counter(root.xpath("//@id", smart_strings=False))
    expected = {"EntityCentralIndexKey": cik, "DocumentType": form_type}
    seen: set[str] = set()
    cover_context = None
    for node in root.iter(_IX + "nonNumeric"):
        namespace, concept = _qname(node, node.get("name", ""))
        if concept not in expected or not re.fullmatch(
            r"https?://xbrl\.sec\.gov/dei/[0-9]{4}", namespace
        ):
            continue
        context = node.get("contextRef")
        if (
            contexts.get(context) is None
            or ids[context] != 1
            or (cover_context is not None and context != cover_context)
            or node.get("continuedAt") is not None
            or node.get("target") is not None
            or "".join(node.itertext()).strip() != expected[concept]
        ):
            return False
        cover_context = context
        seen.add(concept)
    return seen == expected.keys()


def read_ratio_cells(raw: bytes, *, cik: str, end: date) -> list[RatioCell]:
    """Return only table facts with a unique fragment, a consolidated context and a USD unit."""
    if b"nonFraction" not in raw:
        return []
    root = _inline_root(raw)
    if root is None:
        return []
    ids = Counter(root.xpath("//@id", smart_strings=False))
    contexts = _contexts(root, cik.zfill(10), end)
    usd = {
        unit.get("id")
        for unit in root.iter(_X + "unit")
        if len(unit) == 1
        and unit[0].tag == _X + "measure"
        and _qname(unit[0], (unit[0].text or "").strip())
        == ("http://www.xbrl.org/2003/iso4217", "USD")
    }
    # A layout table can wrap several independent statements. Number every
    # table in document order so each fact can use its nearest ancestor.
    tables = {
        table: i
        for i, table in enumerate(
            root.xpath("//h:body//h:table", namespaces={"h": _HTML[1:-1]}),
            1,
        )
    }
    cells: list[RatioCell] = []
    uncitable: set[date | None] = set()
    for node in root.iter(_IX + "nonFraction"):
        namespace, concept = _qname(node, node.get("name", ""))
        if concept not in _CONCEPTS or not re.fullmatch(
            r"https?://fasb.org/us-gaap/[0-9]{4}", namespace
        ):
            continue
        context = node.get("contextRef")
        unit_id = node.get("unitRef")
        if (
            context not in contexts
            or unit_id not in usd
            or not unit_id
            or ids[context] != 1
            or ids[unit_id] != 1
            or (contexts[context] is None) != (concept in {ASSETS, LIABILITIES})
        ):
            continue
        table = next((tables[t] for t in node.iterancestors(_HTML + "table") if t in tables), None)
        label = _visible_row(node, concept)
        if not label or table is None:
            continue
        anchor = node.get("id", "")
        exponent = node.get("scale", "0")
        if (
            ids[anchor] != 1
            or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9._-]{0,127}", anchor)
            or not re.fullmatch(r"-?[0-9]{1,2}", exponent)
            or len(node)
            or node.get("continuedAt") is not None
            or node.get("target") is not None
        ):
            if concept not in STATEMENT_ANCHORS:
                uncitable.add(contexts[context])
            continue
        displayed = (node.text or "").strip()
        amount = _amount(node, displayed, int(exponent))
        if amount is None:
            if concept not in STATEMENT_ANCHORS:
                uncitable.add(contexts[context])
            continue
        precision = node.get("decimals", "")
        decimals = int(precision) if re.fullmatch(r"[+-]?[0-9]{1,2}", precision) else None
        cells.append(
            RatioCell(
                fact_id=anchor,
                table=table,
                context_id=context,
                namespace=namespace,
                concept=concept,
                period_start=contexts[context],
                label=label,
                displayed=displayed,
                scale=int(exponent),
                decimals=decimals if decimals is not None and abs(decimals) <= 12 else None,
                amount=amount,
            )
        )
    # An uncitable second observation can contradict a citable one.
    return [cell for cell in cells if cell.period_start not in uncitable]
