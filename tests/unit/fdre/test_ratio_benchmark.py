from __future__ import annotations

import csv
import hashlib

import pytest
from scripts.benchmarks.filing_ratios import (
    CASES,
    TERMS,
    _covered,
    _document,
    _static_bytes,
    _tables,
)


def test_support_can_span_tables_or_use_an_alternative() -> None:
    row = {"numerator_id": "a|b", "denominator_id": "c", "alternate": ""}
    tables = b"""<html><body>
        <table><tr><td id="b">Assets<table><tr><td>net</td></tr></table></td></tr></table>
        <table><tr><td id="c">Liabilities</td></tr></table></body></html>"""
    texts, ids = _tables(tables)
    assert len(texts) == 2
    assert _covered(row, texts, ids, "assets")
    assert not _covered(row, texts[:1], ids[:1], "assets")
    assert _covered({**row, "alternate": "1"}, texts[:1], ids[:1], "assets")
    assert not _covered(row, ["other"] * 5 + texts, [set() for _ in range(5)] + ids, "other")


def test_manifest_is_unique_and_rejects_different_bytes() -> None:
    seen = set()
    filings: dict[str, tuple[str, ...]] = {}
    with CASES.open() as fp:
        for row in csv.DictReader(fp):
            key = row["accession"], row["metric"]
            assert key not in seen and row["metric"] in TERMS
            seen.add(key)
            source = tuple(
                row[k]
                for k in (
                    "split",
                    "cik",
                    "form",
                    "fixture",
                    "sha256",
                    "period_end",
                    "filename",
                    "available_at",
                )
            )
            assert source == filings.setdefault(row["accession"], source)
            inputs = ("numerator", "numerator_id", "denominator", "denominator_id", "usd_scale")
            assert row["expected"] in ("answer", "abstain")
            assert all(bool(row[k]) == (row["expected"] == "answer") for k in inputs)
            with pytest.raises(ValueError, match="Unexpected bytes"):
                _document(row, b"wrong file")
    assert seen


def test_sec_replay_only_allows_the_changing_trailing_script() -> None:

    raw = b'<html><body>data<script type="text/javascript"  src="dynamic"></script></body></html>'
    expected = b"<html><body>data</body></html>"
    row = {"sha256": hashlib.sha256(expected).hexdigest(), "accession": "example"}
    assert _static_bytes(row, raw) == _static_bytes(row, expected) == expected
    with pytest.raises(ValueError, match="example"):
        _static_bytes(row, raw.replace(b"data", b"other"))
    with pytest.raises(ValueError, match="example"):
        _static_bytes(row, raw.replace(b"></script>", b">content</script>"))
