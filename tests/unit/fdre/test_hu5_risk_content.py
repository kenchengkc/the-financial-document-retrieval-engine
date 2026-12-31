import hashlib
from pathlib import Path

import pytest

from fdre.research.hu5_risk_content import (
    HYPOTHESIS,
    added_sentences,
    read_section,
    score_additions,
)


def test_extract_only_explicit_item_1a_and_verify_document(tmp_path: Path) -> None:
    raw = b"""<html><body><p>Risk Factors</p><p>MD&amp;A commentary.</p>
    <p>Item 1A. Risk Factors</p><p>Our plant</p><p>32</p><p>Table of Contents</p>
    <p>closed last month.</p><table><tr><td>Cash</td></tr></table>
    <p>Item 2. Unregistered sales</p><p>Share repurchases.</p></body></html>"""
    digest = hashlib.sha256(raw).hexdigest()
    path = tmp_path / digest
    path.write_bytes(raw)
    assert read_section(tmp_path, digest) == "Our plant closed last month."
    path.write_bytes(raw + b" ")
    with pytest.raises(ValueError, match="hash"):
        read_section(tmp_path, digest)


def test_novelty_removes_references_numeric_edits_and_duplicate_sentences() -> None:
    old = "A supply shortage interrupted production at three locations in 2025."
    new = "Floods have destroyed inventory at our main distribution facility."
    notice = "There were no material changes to the previously disclosed risks."
    current = f"{notice} {old.replace('2025', '2026')} {new} {new}"
    change = added_sentences(current, old)
    assert change.sentences == (new,)
    assert change.words == 9
    assert change.churn == pytest.approx(1 / 3)
    assert not added_sentences(notice, old).sentences


def test_mean_support_is_separate_from_amount() -> None:
    new = (
        "Our factory closed and revenue fell sharply last month. "
        "A future disruption might also increase the cost of production."
    )
    change = added_sentences(new, "No material changes were made.")
    claims = []

    def predict(text: str, claim: str) -> tuple[float, float, float]:
        claims.append(claim)
        return (0.0, 0.8, 0.2) if text.startswith("Our") else (0.1, 0.1, 0.8)

    assert score_additions(change, predict) == pytest.approx(-0.45)
    assert claims == [HYPOTHESIS, HYPOTHESIS]
    with pytest.raises(ValueError, match="probabilities"):
        score_additions(change, lambda *_: (0.5, 0.5, 0.5))
