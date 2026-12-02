from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(".github/workflows/flagship-risk-churn-acceleration.yml")
CACHED_SPY = {"tiingo_SPY_20120116_20270419.json": '[{"date": "2026-01-02", "adjClose": 100}]'}


def test_production_study_requires_an_explicit_cache_and_dispatch() -> None:
    workflow = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
    assert set(workflow["on"]) == {"workflow_dispatch"}
    inputs = workflow["on"]["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"market_cache_key"}
    assert inputs["market_cache_key"]["required"] == "true"

    steps = workflow["jobs"]["flagship"]["steps"]
    restore = next(s for s in steps if s.get("id") == "market_cache")
    assert restore["with"]["key"] == "${{ inputs.market_cache_key }}"
    assert "restore-keys" not in restore["with"]
    gate = next(s for s in steps if "CACHE_HIT" in s.get("env", {}))
    assert gate["env"]["CACHE_HIT"] == "${{ steps.market_cache.outputs.cache-hit }}"
    schema = next(s for s in steps if s.get("id") == "schema")
    preflight = next(
        s for s in steps if "scripts.research.hu5_market_symbology_preflight" in s.get("run", "")
    )
    study = next(
        s for s in steps if "scripts.research.hu5_risk_churn_acceleration_v2" in s.get("run", "")
    )
    assert (
        steps.index(restore)
        < steps.index(gate)
        < steps.index(schema)
        < steps.index(preflight)
        < steps.index(study)
    )
    assert "--require-observed-endpoints" in preflight["run"]
    assert "--cache-only" in study["run"]
    assert "--max-uncached-market-fetches 0" in study["run"]


@pytest.mark.parametrize(
    ("cache_hit", "files", "error"),
    [
        ("", {}, "gh cache list"),
        ("false", CACHED_SPY, "gh cache list"),
        ("true", {}, "no market price files"),
        ("true", {"market-cache-manifest.json": "{}"}, "no market price files"),
        ("true", {"AAPL_20120116_20270419.json": ""}, "no market price files"),
        ("true", CACHED_SPY, None),
    ],
)
def test_restore_gate_checks_the_key_and_the_restored_files(
    tmp_path: Path, cache_hit: str, files: dict[str, str], error: str | None
) -> None:
    workflow = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
    steps = workflow["jobs"]["flagship"]["steps"]
    gate = next(s for s in steps if "CACHE_HIT" in s.get("env", {}))
    summary = tmp_path / "summary"
    cache_dir = tmp_path / "data/cache/market"
    cache_dir.mkdir(parents=True)
    for name, contents in files.items():
        (cache_dir / name).write_text(contents)
    result = subprocess.run(
        ["bash", "-e", "-c", gate["run"]],
        cwd=tmp_path,
        env={**os.environ, "GITHUB_STEP_SUMMARY": str(summary), "CACHE_HIT": cache_hit},
        capture_output=True,
        text=True,
    )
    if error is None:
        assert result.returncode == 0
    else:
        assert result.returncode != 0
        assert error in summary.read_text()
