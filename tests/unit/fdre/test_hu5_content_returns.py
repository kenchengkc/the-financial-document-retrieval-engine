from pathlib import Path

import pytest

from fdre.research.hu5_content_returns import (
    ContentReturn,
    _partial_rank,
    content_report,
    load_disclosures,
)
from fdre.research.hu5_risk_content import reserved_filings


def test_model_input_is_frozen_and_disjoint_from_previous_study(tmp_path: Path) -> None:
    rows = reserved_filings()
    assert len(rows) == 275
    assert all(x.current.available_at.date().isoformat() >= "2026-04-01" for x in rows.values())
    assert all(x.prior.available_at < x.current.available_at for x in rows.values())
    path = Path("data/evals/results/hu5-risk-content-v1/predictions.json")
    scores, missing, unchanged = load_disclosures(path)
    assert len(scores) == 61
    assert len(scores) + missing + unchanged == len(rows)
    assert all(rows[s.accession].prior.accession_number == s.prior for s in scores)
    assert all(s.sentences > 0 and s.words >= 8 and -1 <= s.content <= 0 for s in scores)
    bad = tmp_path / "predictions.json"
    bad.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="predictions"):
        load_disclosures(bad)


def test_content_and_volume_are_evaluated_on_identical_returns() -> None:
    rows = [
        ContentReturn(
            accession=str(i),
            cik=str(i % 16),
            available_at="2026-04-15" if i < 16 else "2026-08-10",
            start="2026-04-16" if i < 16 else "2026-08-11",
            end="2026-07-16" if i < 16 else "2026-11-06",
            original=-float(i),
            corrected=float(i),
            excess_return=float(i),
            churn=0.5,
            v4=float(i),
        )
        for i in range(32)
    ]
    report = content_report(rows)
    assert report["decision"] == "content"
    assert report["issuers"] == 16
    assert report["filings"] == 32
    assert report["delta"] == pytest.approx(2)
    assert report["partial_rank_correlation"] is None
    assert _partial_rank(0.6, 0.5, 0.3) == pytest.approx(0.45 / (0.75 * 0.91) ** 0.5)
