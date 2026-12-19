import json
from pathlib import Path
from typing import Any

import pytest

from fdre.evals.temporal_entailment import DATA, Trial, _calibrate, _metrics, build_report

REPORT = Path("apps/web/app/lab/report.json")


def test_lab_replays_frozen_excerpts_without_network_or_model_calls() -> None:
    report = build_report()
    assert report == json.loads(REPORT.read_text())
    assert report["calibration_issuers"] == report["evaluation_issuers"] == 16
    assert report["total"] == 192
    assert report["accuracy"] == pytest.approx(172 / 192)
    assert report["baseline_accuracy"] == pytest.approx(152 / 192)
    assert report["pair_accuracy"] == pytest.approx(88 / 128)
    assert report["baseline_pair_accuracy"] == pytest.approx(90 / 128)
    for deal in report["deals"]:
        assert len(deal["trials"]) == 12
        before, filed = deal["cutoffs"]
        source = deal["sources"][-1]
        assert source["available_at"] == filed
        for t in deal["trials"]:
            if t["cutoff"] == before or t["variant"] in ("removed", "planned"):
                assert t["verdict"] == t["expected"] == "unknown"
            if t["variant"] in ("planned", "paraphrase", "earlier"):
                assert t["edited_text"] and t["edited_text"] != source["text"]
            else:
                assert t["edited_text"] is None
            if t["variant"] == "original" and t["verdict"] != "unknown":
                assert t["citation"] == source["accession"] and t["cutoff"] == filed
            else:
                assert t["citation"] is None
            assert (t["confidence"] is None) == (t["verdict"] == "unknown")


def test_real_pending_evidence_and_counterfactuals_are_scored_separately() -> None:
    deal = build_report()["deals"][0]
    assert deal["id"] == "microsoft-activision-blizzard"
    assert deal["sources"][0]["form"] == "10-K"
    a, b = deal["dates"]
    at = deal["cutoffs"][1]
    results = {(t["by"], t["variant"]): t for t in deal["trials"] if t["cutoff"] == at}
    assert results[a, "original"]["verdict"] == results[a, "paraphrase"]["verdict"] == "no"
    assert results[b, "original"]["verdict"] == results[b, "paraphrase"]["verdict"] == "yes"
    assert results[a, "earlier"]["verdict"] == results[b, "earlier"]["verdict"] == "yes"
    assert results[b, "planned"]["baseline"] == "yes"
    assert results[b, "planned"]["verdict"] == results[b, "removed"]["verdict"] == "unknown"


def test_calibration_weights_each_issuer_once_and_ignores_simulations() -> None:
    trials = [Trial.model_validate(t) for t in build_report()["deals"][0]["trials"]]
    original, edited = trials[1], trials[4]
    wrong = original.model_copy(update={"verdict": "yes"})
    rates = _calibrate([[original, original, original], [wrong, edited]])
    assert rates == {"explicit close": {"issuers": 2, "confidence": 0.5}}
    original.confidence, edited.confidence = 0.7, 0.8
    wrong.confidence = 0.7
    metrics = _metrics([[wrong, edited]])
    assert metrics["pair_accuracy"] == 0
    assert metrics["brier"] == pytest.approx((0.7**2 + 0.2**2) / 2)
    assert metrics["risk_curve"][70] == {"threshold": 0.7, "answered": 2, "errors": 1}
    assert metrics["risk_curve"][71] == {"threshold": 0.71, "answered": 1, "errors": 0}
    assert metrics["risk_curve"][-1]["answered"] == 0
    wrong.confidence = edited.confidence = None
    assert _metrics([[wrong, edited]])["brier"] is None


def _copy_data(directory: Path) -> list[dict[str, Any]]:
    for name in ("temporal_acquisitions.json", "temporal_pending.json"):
        (directory / name).write_bytes((DATA / name).read_bytes())
    records: list[dict[str, Any]] = json.loads(
        (directory / "temporal_acquisitions.json").read_text()
    )
    return records


def test_changing_evaluation_outcomes_cannot_change_confidence(tmp_path: Path) -> None:
    records = _copy_data(tmp_path)
    records[0]["text"] = records[0]["text"].replace("completed", "finalized")
    (tmp_path / "temporal_acquisitions.json").write_text(json.dumps(records))
    original, changed = build_report(), build_report(tmp_path)
    assert changed["accuracy"] != original["accuracy"]
    assert changed["digest"] != original["digest"]
    assert changed["calibration"] == original["calibration"]


@pytest.mark.parametrize("invalid", ["issuer", "cik", "accession", "url", "available_at", "prior"])
def test_rejects_overlap_or_invalid_lineage(tmp_path: Path, invalid: str) -> None:
    records = _copy_data(tmp_path)
    first = records[0]
    other = next(d for d in records if d["split"] == "calibration")
    if invalid == "prior":
        path = tmp_path / "temporal_pending.json"
        pending = json.loads(path.read_text())
        pending[0]["available_at"] = first["available_at"]
        path.write_text(json.dumps(pending))
    elif invalid == "issuer":
        other["issuer"] = first["issuer"].upper()
    elif invalid == "cik":
        other["url"] = other["url"].replace(other["url"].split("/")[-3], "789019")
    elif invalid == "accession":
        other["accession"] = first["accession"]
    elif invalid == "url":
        first["url"] = first["url"].replace("www.sec.gov", "example.org")
    else:
        first["available_at"] = "2023-10-24T16:07:40"
    (tmp_path / "temporal_acquisitions.json").write_text(json.dumps(records))
    with pytest.raises(ValueError):
        build_report(tmp_path)


def test_utc_cutoffs_identify_the_same_trials_in_the_browser(tmp_path: Path) -> None:
    records = _copy_data(tmp_path)
    records[0]["available_at"] = "2023-10-24T20:07:40Z"
    (tmp_path / "temporal_acquisitions.json").write_text(json.dumps(records))
    deal = build_report(tmp_path)["deals"][0]
    assert deal["cutoffs"] == sorted({t["cutoff"] for t in deal["trials"]})
    assert deal["cutoffs"][-1] == deal["sources"][-1]["available_at"]
