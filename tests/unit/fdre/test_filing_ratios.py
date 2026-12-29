import hashlib
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient
from scripts.ingestion.download_filings import process_documents, reindex_ratios
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from apps.api.app.db import Base, get_db_session
from apps.api.app.main import create_app
from apps.api.app.models import Company, Document
from fdre.parsing.html_filing_parser import HtmlFilingParser
from fdre.parsing.sec_provenance import parse_sec_filing_bytes
from fdre.research.filing_ratios import calculate_ratio, index_ratio_cells

ACC = "0000000001-25-000042"
END = date(2025, 6, 30)
AT = datetime(2025, 7, 17, 20, 8, 30, tzinfo=UTC)
URL = "https://www.sec.gov/Archives/edgar/data/1/000000000125000042/ex-20250630.htm"


def _context(name: str, start: str = "", segment: str = "") -> str:
    end = f"<x:instant>{END}</x:instant>"
    if start:
        end = f"<x:startDate>{start}</x:startDate><x:endDate>{END}</x:endDate>"
    return f"""<x:context id="{name}"><x:entity>
    <x:identifier scheme="http://www.sec.gov/CIK">0000000001</x:identifier>{segment}
    </x:entity><x:period>{end}</x:period></x:context>"""


def _row(key: str, concept: str, value: str, context: str, attributes: str = "") -> str:
    return f"""<table><tr><td>{concept}</td><td><ix:nonFraction id="{key}"
      name="g:{concept}" contextRef="{context}" unitRef="usd" decimals="-3"
      {attributes}>{value}</ix:nonFraction></td></tr></table>"""


def _filing(*rows: str, statement: bool = True) -> bytes:
    if statement:
        rows = (_table(*rows, TAX),)
    return f"""<html xmlns="http://www.w3.org/1999/xhtml"
    xmlns:g="http://fasb.org/us-gaap/2025" xmlns:x="http://www.xbrl.org/2003/instance"
    xmlns:iso="http://www.xbrl.org/2003/iso4217"
    xmlns:ixt="http://www.xbrl.org/inlineXBRL/transformation/2020-02-12"
    xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"><body>
    <ix:header><ix:resources>
    <x:unit id="usd"><x:measure>iso:USD</x:measure></x:unit>
    {_context("instant")}{_context("segment", segment="<x:segment/>")}
    {_context("quarter", "2025-04-01")}{_context("ytd", "2025-01-01")}
    </ix:resources></ix:header>{"".join(rows)}</body></html>""".encode()


ASSETS = _row("a", "AssetsCurrent", "1,200", "instant", 'scale="3" format="ixt:num-dot-decimal"')
LIABILITIES = _row("l", "LiabilitiesCurrent", "2", "instant", 'scale="6"')
INCOME = _row("i", "OperatingIncomeLoss", "34", "quarter", 'scale="3" sign="-"')
TAX = _row("tax", "IncomeTaxExpenseBenefit", "3", "quarter")
REVENUE = _row("r", "Revenues", "250", "quarter", 'scale="3"')


def _document(raw: bytes, **changes: object) -> Document:
    doc = Document(
        company=Company(cik="0000000001", ticker="EX", name="Example"),
        source_type="sec",
        form_type="10-Q",
        is_amendment=False,
        period_end_date=END,
        accepted_at=AT,
        available_at=AT,
        accession_number=ACC,
        primary_document_url=URL,
        sha256_hash=hashlib.sha256(raw).hexdigest(),
    )
    for key, value in changes.items():
        setattr(doc, key, value)
    index_ratio_cells(doc, raw)
    return doc


def test_current_ratio_uses_consolidated_cells_across_tables_and_scales() -> None:
    division = _row("s", "AssetsCurrent", "999", "segment")
    doc = _document(_filing(division, LIABILITIES, ASSETS, statement=False))
    result = calculate_ratio(doc, "current_ratio", AT)
    assert result.reason is None
    answer = result.calculation
    assert answer is not None
    assert answer.value == Decimal("0.60")
    assert answer.numerator.fact_id == "a"
    assert answer.numerator.amount == 1200000
    assert answer.denominator.amount == 2000000
    assert answer.numerator.displayed == "1,200"
    assert answer.source_url == URL
    assert answer.period_start is None
    assert answer.raw_sha256 == doc.sha256_hash


def test_margin_preserves_loss_and_ignores_ytd_and_equal_duplicate() -> None:
    ytd = _row("y", "OperatingIncomeLoss", "98", "ytd")
    duplicate = _row("dup", "SalesRevenueNet", "250000", "quarter")
    doc = _document(_filing(ytd, INCOME, REVENUE, duplicate))
    answer = calculate_ratio(doc, "operating_margin", AT).calculation
    assert answer is not None
    assert answer.period_start == date(2025, 4, 1)
    assert answer.value == Decimal("-13.60")
    assert answer.numerator.amount == -34000
    assert answer.denominator.amount == 250000


@pytest.mark.parametrize(
    "rows",
    [
        [INCOME, REVENUE, _row("sales", "SalesRevenueNet", "240", "quarter", 'scale="3"')],
        [INCOME, _row("wrong", "Revenues", "250", "ytd")],
        [INCOME, REVENUE.replace("250", "0")],
        [INCOME, REVENUE.replace("250", "abc")],
        [INCOME, REVENUE.replace('scale="3"', 'scale="999999"')],
        [INCOME, REVENUE.replace("Revenues", "OtherRevenues")],
        [INCOME, REVENUE.replace('id="r"', 'id="i"')],
        [INCOME, REVENUE.replace("<table>", '<table style="display:none">')],
        [INCOME, REVENUE.replace("250", "2,50")],
        [INCOME, REVENUE.replace('unitRef="usd"', 'unitRef="other"')],
        [INCOME, REVENUE.replace('scale="3"', 'format="ixt:num-comma-decimal"')],
    ],
)
def test_conflicting_or_unusable_source_is_not_an_answer(rows: list[str]) -> None:
    result = calculate_ratio(_document(_filing(*rows)), "operating_margin", AT)
    assert result.calculation is None and result.reason


@pytest.mark.parametrize(
    "old,new",
    [
        (b"0000000001", b"0000000002"),
        (b"iso:USD", b"iso:EUR"),
        (b"fasb.org", b"example.com"),
        (b"2025-06-30", b"2024-06-30"),
        (b"</html>", b""),
        (b'<x:unit id="usd">', b'<x:unit id="usd"/><x:unit id="usd">'),
    ],
)
def test_rejects_wrong_scope_and_malformed_xml(old: bytes, new: bytes) -> None:
    doc = _document(_filing(ASSETS, LIABILITIES).replace(old, new))
    assert calculate_ratio(doc, "current_ratio", AT).calculation is None


def test_both_timestamps_are_required_and_source_binding_survives_reimport() -> None:
    raw = _filing(ASSETS, LIABILITIES)
    for field in ("accepted_at", "available_at"):
        for value in (None, AT + timedelta(seconds=1)):
            doc = _document(raw, **{field: value})
            assert calculate_ratio(doc, "current_ratio", AT).calculation is None
    for field, changed in [
        ("sha256_hash", "0" * 64),
        ("period_end_date", date(2024, 12, 31)),
        ("accession_number", "0000000001-25-000043"),
        ("primary_document_url", "https://example.com"),
        ("form_type", "10-K"),
        ("is_amendment", True),
    ]:
        doc = _document(raw)
        setattr(doc, field, changed)
        assert calculate_ratio(doc, "current_ratio", AT).calculation is None
    with pytest.raises(ValueError):
        calculate_ratio(_document(raw), "current_ratio", AT.replace(tzinfo=None))


def test_ingestion_to_api_uses_exact_offset_and_never_reads_a_file_at_request_time(
    tmp_path: Path,
) -> None:
    raw = _filing(ASSETS, LIABILITIES)
    path = tmp_path / "test.html"
    path.write_bytes(raw)
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        doc = _document(raw, local_path=str(path))
        doc.metadata_json = {"existing": True}
        session.add(doc)
        session.commit()
        process_documents(
            session,
            downloader=None,
            parser=HtmlFilingParser(),
            tickers=["EX"],
            form_types=["10-Q"],
            limit=1,
            download=False,
            parse=True,
        )
        assert doc.metadata_json["existing"]
        path.unlink()
    app = create_app()

    def override() -> Iterator[Session]:
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db_session] = override
    with TestClient(app) as client:
        params = {"accession_number": ACC, "metric": "current_ratio"}

        def get(when: str) -> httpx.Response:
            return cast(
                httpx.Response, client.get("/research/ratio", params={**params, "as_of": when})
            )

        assert get("2025-07-17T20:08:30").status_code == 422
        assert get("2025-07-17T21:08:29+01:00").json() == {
            "calculation": None,
            "reason": "filing_unavailable",
        }
        result = get("2025-07-17T16:08:30-04:00").json()
        assert result["calculation"]["value"] == "0.60"
        assert result["calculation"]["numerator"]["fact_id"] == "a"


@pytest.mark.parametrize(
    "bad",
    [
        _row(
            "nil",
            "OperatingIncomeLoss",
            "",
            "quarter",
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xsi:nil="true" format="ixt:fixed-zero"',
        ),
        _row("dash", "OperatingIncomeLoss", "90", "quarter", 'format="ixt:fixed-zero"'),
        _row("empty", "OperatingIncomeLoss", "", "quarter", 'format="ixt:fixed-zero"'),
    ],
)
def test_only_explicit_zeros_are_numbers(bad: str) -> None:
    assert (
        calculate_ratio(_document(_filing(bad, REVENUE)), "operating_margin", AT).calculation
        is None
    )
    zero = _row("dash", "OperatingIncomeLoss", "—", "quarter", 'format="ixt:fixed-zero"')
    answer = calculate_ratio(_document(_filing(zero, REVENUE)), "operating_margin", AT).calculation
    assert answer and answer.value == 0


def test_uncitable_alternate_cannot_hide_a_conflict() -> None:
    unlinked = _row("x", "OperatingIncomeLoss", "91", "quarter", 'scale="3"').replace('id="x"', "")
    raw = _filing(INCOME, REVENUE, unlinked, ASSETS, LIABILITIES)
    doc = _document(raw)
    assert calculate_ratio(doc, "operating_margin", AT).calculation is None
    assert calculate_ratio(doc, "current_ratio", AT).calculation is not None


def test_projection_requires_intact_cells_and_source() -> None:
    raw = _filing(INCOME, REVENUE)
    for changed in ("34000", "1e999"):
        doc = _document(raw)
        assert doc.metadata_json
        doc.metadata_json["ratio_cells_v1"]["cells"][0]["amount"] = changed
        assert calculate_ratio(doc, "operating_margin", AT).reason == "unverified_source"
    doc = _document(raw)
    assert doc.metadata_json

    _, provenance = parse_sec_filing_bytes(
        raw, parser=HtmlFilingParser(), source_url=URL.replace("ex-", "wrong-")
    )
    doc.metadata_json["sec_parse_provenance"] = provenance.model_dump(mode="json")
    assert calculate_ratio(doc, "operating_margin", AT).reason == "unverified_source"


def test_decimal_context_does_not_round_inputs() -> None:

    with localcontext() as context:
        context.prec = 3
        raw = _filing(INCOME.replace("34", "123456"), REVENUE.replace("250", "125000"))
        doc = _document(raw)
        result = calculate_ratio(doc, "operating_margin", AT)
    assert result.calculation and result.calculation.value == Decimal("-98.76")


def test_a_filing_cannot_supply_a_future_period() -> None:
    early = datetime(2025, 6, 29, tzinfo=UTC)
    doc = _document(_filing(ASSETS, LIABILITIES), accepted_at=early, available_at=early)
    assert calculate_ratio(doc, "current_ratio", early).calculation is None


def _table(*rows: str) -> str:
    return "".join(rows).replace("</table><table>", "")


@pytest.mark.parametrize("total", ["Revenues", "RegulatedAndUnregulatedOperatingRevenue"])
@pytest.mark.parametrize(
    "contract",
    [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
    ],
)
def test_use_statement_revenue_instead_of_customer_component(total: str, contract: str) -> None:
    component = _row("contracts", contract, "130", "quarter", 'scale="3"')
    revenue = REVENUE.replace("Revenues", total)
    for table in (
        _table(component, revenue, INCOME, TAX),
        _table(INCOME, revenue, TAX) + component,
    ):
        answer = calculate_ratio(
            _document(_filing(table, statement=False)), "operating_margin", AT
        ).calculation
        assert answer is not None and answer.denominator.fact_id == "r"
        assert answer.value == Decimal("-13.60")
    conflict = _row("other", "Revenues", "222", "quarter", 'scale="3"')
    for rows in (
        _table(component, INCOME, TAX) + revenue,
        _table(INCOME, component, revenue, TAX) + conflict,
    ):
        assert (
            calculate_ratio(
                _document(_filing(rows, statement=False)), "operating_margin", AT
            ).reason
            == "conflicting_inputs"
        )


def test_reindex_only_verifies_cached_bytes_and_keeps_existing_elements(tmp_path: Path) -> None:

    raw = _filing(ASSETS, LIABILITIES)
    local = tmp_path / "issuer.htm"
    local.write_bytes(raw)
    doc = _document(raw, local_path=str(local))
    _, provenance = parse_sec_filing_bytes(raw, source_url=URL)
    doc.metadata_json = {"sec_parse_provenance": provenance.model_dump(mode="json")}
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(doc)
        session.commit()
        assert calculate_ratio(doc, "current_ratio", AT).reason == "unverified_source"
        reindex_ratios(session, [doc])
        assert calculate_ratio(doc, "current_ratio", AT).calculation
        assert doc.metadata_json and doc.metadata_json[
            "sec_parse_provenance"
        ] == provenance.model_dump(mode="json")
        local.write_bytes(raw + b"\n")
        with pytest.raises(ValueError, match=ACC):
            reindex_ratios(session, [doc])
        session.rollback()
        assert calculate_ratio(doc, "current_ratio", AT).calculation


def test_a_segment_schedule_cannot_supply_consolidated_income() -> None:
    segment = INCOME.replace(">OperatingIncomeLoss<", ">Total segment profit<")
    for tables in (
        [_table(REVENUE, TAX), segment],
        [_table(segment, REVENUE)],
        [_table(REVENUE, INCOME), TAX],
        [_table(REVENUE, INCOME, TAX.replace("quarter", "ytd"))],
        [_table(segment, REVENUE, TAX)],
    ):
        source = _document(_filing(*tables, statement=False))
        assert calculate_ratio(source, "operating_margin", AT).reason == "missing_inputs"
    raw = _filing(
        _table(INCOME, REVENUE, TAX.replace("IncomeTaxExpenseBenefit", "NetIncomeLoss")),
        statement=False,
    )
    answer = calculate_ratio(_document(raw), "operating_margin", AT).calculation
    assert answer and answer.statement_anchor and answer.statement_anchor.concept == "NetIncomeLoss"


@pytest.mark.parametrize(
    ("concept", "label"),
    [
        ("Revenues", "Total segment revenue"),
        ("Revenues", "Non-GAAP sales"),
        ("OperatingIncomeLoss", "Non\u2011GAAP profit"),
        ("IncomeTaxExpenseBenefit", "Adjusted tax expense"),
    ],
)
def test_every_statement_cell_must_support_consolidated_income(concept: str, label: str) -> None:
    table = _table(INCOME, REVENUE, TAX).replace(f">{concept}<", f">{label}<")
    doc = _document(_filing(table, statement=False))
    assert calculate_ratio(doc, "operating_margin", AT).reason == "missing_inputs"


def test_layout_table_cannot_join_independent_statements() -> None:
    rows = f"<tr><td>{_table(INCOME, REVENUE)}</td></tr><tr><td>{TAX}</td></tr>"
    doc = _document(_filing(f"<table>{rows}</table>", statement=False))
    assert calculate_ratio(doc, "operating_margin", AT).reason == "missing_inputs"
    nested = f"<table><tr><td>{_table(INCOME, REVENUE, TAX)}</td></tr></table>"
    doc = _document(_filing(nested, statement=False))
    answer = calculate_ratio(doc, "operating_margin", AT).calculation
    assert answer and answer.numerator.table == answer.denominator.table == 2


def test_agreeing_summary_does_not_mask_a_complete_statement() -> None:
    summary = _table(INCOME.replace('id="i"', 'id="i2"'), TAX.replace('id="tax"', 'id="tax2"'))
    statement = _table(INCOME, REVENUE, TAX)
    for tables in ((summary, statement), (statement, summary)):
        doc = _document(_filing(*tables, statement=False))
        answer = calculate_ratio(doc, "operating_margin", AT).calculation
        assert answer and answer.numerator.fact_id == "i" and answer.value == Decimal("-13.60")
    doc = _document(_filing(summary.replace("34", "76"), statement, statement=False))
    assert calculate_ratio(doc, "operating_margin", AT).reason == "conflicting_inputs"


def test_reported_sales_may_include_assessed_tax_but_cannot_mix_bases() -> None:
    gross = _row(
        "gross",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "500",
        "quarter",
        'scale="3"',
    )
    net = _row(
        "net", "RevenueFromContractWithCustomerExcludingAssessedTax", "450", "quarter", 'scale="3"'
    )
    answer = calculate_ratio(_document(_filing(INCOME, gross)), "operating_margin", AT).calculation
    assert answer and answer.denominator.fact_id == "gross" and answer.value == Decimal("-6.80")
    mixed = _document(_filing(INCOME, gross, net))
    assert calculate_ratio(mixed, "operating_margin", AT).reason == "conflicting_inputs"


def test_rounded_notes_do_not_override_a_more_precise_complete_statement() -> None:
    income = INCOME.replace("34", "629737")
    sales = REVENUE.replace("250", "2978890")
    statement = _table(income, sales, TAX)
    note = (
        _table(
            income.replace('id="i"', 'id="in"').replace("629737", "629.7"),
            sales.replace('id="r"', 'id="rn"').replace("2978890", "2978.9"),
            TAX.replace('id="tax"', 'id="tn"'),
        )
        .replace('scale="3"', 'scale="6"')
        .replace('decimals="-3"', 'decimals="-5"')
    )
    for tables in ((statement, note), (note, statement)):
        doc = _document(_filing(*tables, statement=False))
        result = calculate_ratio(doc, "operating_margin", AT).calculation
        assert result and result.value == Decimal("-21.14")
        assert result.numerator.fact_id == "i" and result.denominator.fact_id == "r"
        assert result.numerator.decimals == result.denominator.decimals == -3

    # The precise cells must still form a complete statement together.
    incomplete = _document(_filing(_table(income, TAX), sales, note, statement=False))
    assert calculate_ratio(incomplete, "operating_margin", AT).calculation is None


def test_rounding_cannot_resolve_different_concepts_or_inconsistent_reports() -> None:
    exact = REVENUE.replace("250", "2501")
    coarse = (
        REVENUE.replace('id="r"', 'id="coarse"')
        .replace("250", "2.5")
        .replace('scale="3"', 'scale="6"')
        .replace('decimals="-3"', 'decimals="-5"')
    )
    # Each of 2,499 and 2,501 thousand rounds to 2.5 million. They still disagree.
    conflicting = exact.replace('id="r"', 'id="other"').replace("2501", "2499")
    for other in (
        coarse + conflicting,
        coarse.replace("2.5", "2.6"),
        coarse.replace("Revenues", "SalesRevenueNet"),
        coarse.replace('decimals="-5"', 'decimals="INF"'),
        coarse.replace('decimals="-5"', 'decimals="-3000000"'),
        coarse.replace('decimals="-5"', ""),
        coarse.replace('decimals="-5"', 'decimals="-3"'),
    ):
        doc = _document(_filing(INCOME, exact, other))
        assert calculate_ratio(doc, "operating_margin", AT).reason == "conflicting_inputs"
