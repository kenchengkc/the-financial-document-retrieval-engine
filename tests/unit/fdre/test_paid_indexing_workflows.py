from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOWS = [("ingest.yml", "ingest"), ("sp500-ingest.yml", "ingest-batch")]
WORKFLOW_DIR = Path(__file__).resolve().parents[3] / ".github" / "workflows"


def _workflow(name: str) -> dict[str, Any]:
    # GitHub uses YAML 1.2; BaseLoader keeps `on` from becoming a YAML 1.1 boolean.
    workflow = yaml.load((WORKFLOW_DIR / name).read_text(), Loader=yaml.BaseLoader)
    assert isinstance(workflow, dict)
    return workflow


def _environment(values: dict[str, str], context: dict[str, str]) -> dict[str, str]:
    def expression(match: re.Match[str]) -> str:
        for term in match[1].split("||"):
            term = term.strip()
            value = term[1:-1] if term.startswith("'") else context.get(term, "")
            if value:
                return value
        return ""

    return {
        key: re.sub(r"\$\{\{\s*(.*?)\s*\}\}", expression, value)
        for key, value in values.items()
    }


@pytest.mark.parametrize(("workflow_name", "job_name"), WORKFLOWS)
@pytest.mark.parametrize("provider", ["voyage", "openai"])
@pytest.mark.parametrize("approval", [None, "false", "true"])
def test_paid_prerequisites_require_manual_approval(
    tmp_path: Path,
    workflow_name: str,
    job_name: str,
    provider: str,
    approval: str | None,
) -> None:
    workflow = _workflow(workflow_name)
    output = tmp_path / "output"
    context = {
        "secrets.DATABASE_URL": "fake-database",
        "secrets.SEC_USER_AGENT": "unit-test",
        "secrets.VOYAGE_API_KEY": "fake-voyage-key",
        "secrets.OPENAI_API_KEY": "fake-openai-key",
        "vars.EMBEDDING_PROVIDER": provider,
        # A repository variable must never authorize scheduled paid calls.
        "vars.PAID_EMBEDDING_INDEXING_ENABLED": "true",
    }
    if approval is not None:
        context["github.event.inputs.allow_paid_indexing"] = approval
    prerequisites = workflow["jobs"]["prerequisites"]
    env = _environment(prerequisites["env"], context)
    result = subprocess.run(
        ["bash", "-e", "-c", prerequisites["steps"][0]["run"]],
        env={**os.environ, **env, "GITHUB_OUTPUT": str(output)},
        check=True,
        capture_output=True,
        text=True,
    )
    assert output.read_text().strip() == f"enabled={'true' if approval == 'true' else 'false'}"
    if approval != "true":
        assert "paid" in result.stdout.lower()
    job_env = _environment(workflow["jobs"][job_name]["env"], context)
    assert job_env.get("PAID_EMBEDDING_INDEXING_ENABLED") == (approval or "false")


@pytest.mark.parametrize(
    ("workflow_name", "provider"),
    [
        ("ingest.yml", "local_hash"),
        ("sp500-ingest.yml", "local_hash"),
        ("sp500-ingest.yml", "voyage"),
        ("sp500-ingest.yml", "openai"),
    ],
)
def test_free_and_research_archive_ingestion_remain_available(
    tmp_path: Path, workflow_name: str, provider: str
) -> None:
    prerequisites = _workflow(workflow_name)["jobs"]["prerequisites"]
    context = {
        "secrets.DATABASE_URL": "fake-database",
        "secrets.SEC_USER_AGENT": "unit-test",
        "vars.EMBEDDING_PROVIDER": provider,
    }
    if provider != "local_hash":
        context["github.event.inputs.archive_spec"] = "2010-01-01:2025-12-31:true"
    output = tmp_path / "output"
    subprocess.run(
        ["bash", "-e", "-c", prerequisites["steps"][0]["run"]],
        env={
            **os.environ,
            **_environment(prerequisites["env"], context),
            "GITHUB_OUTPUT": str(output),
        },
        check=True,
        capture_output=True,
        text=True,
    )
    assert output.read_text().strip() == "enabled=true"


@pytest.mark.parametrize(("workflow_name", "job_name"), WORKFLOWS)
def test_paid_manual_input_defaults_off_and_price_reaches_ingest_job(
    workflow_name: str, job_name: str
) -> None:
    workflow = _workflow(workflow_name)
    approval_input = workflow["on"]["workflow_dispatch"]["inputs"].get("allow_paid_indexing")
    assert approval_input is not None
    assert approval_input["type"] == "boolean"
    assert approval_input["default"] == "false"
    env = workflow["jobs"][job_name]["env"]
    assert _environment(env, {}).get("EMBEDDING_COST_PER_MILLION_TOKENS") == "0"
    priced_env = _environment(env, {"vars.EMBEDDING_COST_PER_MILLION_TOKENS": "0.12"})
    assert priced_env.get("EMBEDDING_COST_PER_MILLION_TOKENS") == "0.12"


def test_weekly_keyword_import_checks_budget_before_database_work() -> None:
    job = _workflow("weekly-filings.yml")["jobs"]["filings"]
    assert job["env"]["PAID_EMBEDDING_INDEXING_ENABLED"] == "false"
    assert "VOYAGE_API_KEY" not in str(job)
    assert "DATABASE_URL" not in job["env"]
    database_steps = [step for step in job["steps"] if "DATABASE_URL" in step.get("env", {})]
    assert len(database_steps) == 1
    step = database_steps[0]
    assert step["if"] == "steps.mode.outputs.publish == 'true'"
    assert step["env"]["NEON_ORG_ID"] == "${{ vars.NEON_ORG_ID }}"
    assert step["env"]["NEON_BILLING_API_KEY"] == "${{ secrets.NEON_BILLING_API_KEY }}"
    assert step["run"].strip() == "python -m scripts.ingestion.weekly_filings --publish"
    daily = next(
        s for s in job["steps"] if s.get("run") == "python -m scripts.ingestion.weekly_filings"
    )
    assert set(daily["env"]) == {"SEC_USER_AGENT"}
    assert "!inputs.check_budget" in daily["if"]
    verify = next(s for s in job["steps"] if "--check-budget" in s.get("run", ""))
    assert set(verify["env"]) == {"NEON_ORG_ID", "NEON_BILLING_API_KEY"}


def test_verification_only_reads_one_selected_import() -> None:
    workflow = _workflow("weekly-filings.yml")
    job = workflow["jobs"]["verify"]
    assert job["needs"] == "filings"
    assert job["environment"] == "filing-import-verification"
    assert "needs.filings.result == 'success'" in job["if"]
    assert "needs.filings.outputs.run_key != ''" in job["if"]
    assert "needs.filings.outputs.deployed == 'true'" in job["if"]
    filings = workflow["jobs"]["filings"]
    assert filings["outputs"]["deployed"] == "${{ steps.railway.outputs.deployed }}"
    check = next(s for s in filings["steps"] if s.get("id") == "railway")
    assert "steps.publish.outputs.run_key != ''" in check["if"]
    date_gate = (
        "startsWith(steps.publish.outputs.started_at, "
        "format('{0}T', vars.KEYWORD_VERIFY_DATE))"
    )
    assert date_gate in check["if"]
    assert check["run"] == workflow["jobs"]["backup_ready"]["steps"][0]["run"]
    assert job["env"] == {"PAID_EMBEDDING_INDEXING_ENABLED": "false"}
    assert "VOYAGE_API_KEY" not in str(workflow)
    assert "--publish" not in str(job)
    usage, search = [step for step in job["steps"] if "run" in step]
    assert usage["run"].endswith("verify_weekly_filings usage")
    assert "DATABASE_URL" not in usage["env"]
    assert search["run"].endswith("verify_weekly_filings search")
    assert search["env"] == {
        "DATABASE_URL": "${{ secrets.DATABASE_URL_DIRECT }}",
        "IMPORT_RUN_KEY": "${{ needs.filings.outputs.run_key }}",
    }


@pytest.mark.parametrize("state", ["pending", "failure", "unavailable", "success"])
def test_backup_waits_only_after_railway_deploys(tmp_path: Path, state: str) -> None:
    jobs = _workflow("weekly-filings.yml")["jobs"]
    ready = jobs["backup_ready"]
    assert ready["permissions"] == {"statuses": "read"}
    assert "inputs.backup_date == vars.KEYWORD_VERIFY_DATE" in ready["if"]
    assert "!inputs.check_budget" in ready["if"]
    assert "github.ref == 'refs/heads/main'" in ready["if"]
    assert jobs["standby"]["needs"] == "backup_ready"
    assert jobs["standby"]["if"] == "needs.backup_ready.outputs.deployed == 'true'"

    output = tmp_path / "output"
    summary = tmp_path / "summary"
    stub = """
gh() {
  [[ "$2" == "repos/owner/fdre/commits/selected/status" ]] || return 1
  [[ "$STATE" != unavailable ]] || return 1
  printf '{"statuses":[{"context":"Vercel","state":"success"},
    {"context":"thefdre - thefdre-api","state":"%s"}]}' "$STATE"
}
"""
    subprocess.run(
        ["bash", "-eo", "pipefail", "-c", stub + ready["steps"][0]["run"]],
        env={
            "PATH": os.environ["PATH"],
            "GITHUB_REPOSITORY": "owner/fdre",
            "GITHUB_SHA": "selected",
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(summary),
            "STATE": state,
        },
        check=True,
    )
    if state == "success":
        assert output.read_text().strip() == "deployed=true"
        assert not summary.exists()
    else:
        assert not output.exists()
        assert "Skipping the timer" in summary.read_text()


@pytest.mark.parametrize(
    ("day", "time", "weekday", "accepted"),
    [
        ("2027-01-02", "0926", "6", False),
        ("2027-01-02", "0927", "6", True),
        ("2027-01-02", "1027", "6", True),
        ("2027-01-03", "1027", "7", False),
        ("2027-01-09", "1027", "6", False),
    ],
)
def test_backup_timer_only_releases_on_requested_saturday(
    day: str, time: str, weekday: str, accepted: bool
) -> None:
    workflow = _workflow("weekly-filings.yml")
    standby = workflow["jobs"]["standby"]
    assert "concurrency" not in workflow
    filings = workflow["jobs"]["filings"]
    assert filings["concurrency"]["cancel-in-progress"] == "false"
    assert "needs.standby.result == 'success'" in filings["if"]
    assert standby["environment"] == "filing-import-standby"
    assert "secrets." not in str(standby)
    date = f"""
date() {{ case "$2" in +%F) echo {day};; +%u) echo {weekday};; *) echo {time};; esac; }}
"""
    result = subprocess.run(
        ["bash", "-e", "-c", date + "\n" + standby["steps"][0]["run"]],
        env={"BACKUP_DATE": "2027-01-02"},
        capture_output=True,
    )
    assert (result.returncode == 0) == accepted


@pytest.mark.parametrize(
    ("trigger", "prior", "expected"),
    [
        ("manual", "none", ""),
        ("daily", "none", ""),
        ("saturday", "none", "publish=true"),
        ("backup", "none", "publish=true"),
        ("backup", "failed", "publish=true"),
        ("backup", "skipped", "publish=true"),
        ("backup", "success", "duplicate=true"),
        ("saturday", "success", "duplicate=true"),
        ("backup", "unavailable", ""),
        ("backup", "retry", "duplicate=true"),
        ("backup", "expired", ""),
    ],
)
def test_only_one_import_attempt_after_a_successful_check(
    tmp_path: Path, trigger: str, prior: str, expected: str
) -> None:
    workflow = _workflow("weekly-filings.yml")
    mode = next(s for s in workflow["jobs"]["filings"]["steps"] if s.get("id") == "mode")
    saturday = workflow["on"]["schedule"][1]["cron"]
    assert mode["env"]["SATURDAY"] == "${{ github.event.schedule == '" + saturday + "' }}"
    assert saturday == "27 9 * * 6"
    marker = next(
        step
        for step in workflow["jobs"]["filings"]["steps"]
        if step.get("name") == "Finish Saturday check"
    )
    assert "steps.publish.outputs.budget_checked == 'true'" in marker["if"]
    assert "steps.publish.outcome == 'success'" in marker["if"]
    output = tmp_path / "output"
    output.touch()
    summary = tmp_path / "summary"
    # A completed billing-only run must never count as the Saturday import.
    stubs = r"""
date() { if [[ $2 == +%F ]]; then echo 2027-01-02; else echo 6; fi; }
sleep() { touch "$GITHUB_OUTPUT.retry"; }
gh() {
  [[ $PRIOR != unavailable ]] || return 1
  if [[ $PRIOR == retry ]]; then
    [[ -f "$GITHUB_OUTPUT.retry" ]] || return 1
    PRIOR=success
  fi
  case "$2" in
    */workflows/*)
      echo '{"workflow_runs":[
        {"id":1,"event":"workflow_dispatch","display_title":"SEC filing checks"},
        {"id":2,"event":"schedule","created_at":"2027-01-02T09:27:00Z"},
        {"id":3,"event":"workflow_dispatch","display_title":"Filing backup for 2027-01-02"}
      ]}' ;;
    */runs/1/jobs|*/runs/"$GITHUB_RUN_ID"/jobs) return 1 ;;
    */jobs)
      if [[ $PRIOR == none ]]; then echo '{"jobs":[]}'; return; fi
      echo '{"jobs":[{"steps":[{"name":"Finish Saturday check",
      "conclusion":"'"$PRIOR"'"}]}]}' ;;
    *) return 1 ;;
  esac
}
"""
    result = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", stubs + mode["run"]],
        env={
            "PATH": os.environ["PATH"],
            "APPROVED_MONTH": "2026-12" if prior == "expired" else "2027-01",
            "VERIFY_DATE": "2027-01-02",
            "BACKUP_DATE": "2027-01-02" if trigger == "backup" else "",
            "SATURDAY": str(trigger == "saturday").lower(),
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_RUN_ID": "3" if trigger == "backup" else "2",
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(summary),
            "PRIOR": prior,
        },
        capture_output=True,
        text=True,
    )
    assert (result.returncode != 0) == (prior == "unavailable"), result.stderr
    assert output.read_text().strip() == expected


def test_chained_batch_does_not_inherit_paid_approval(tmp_path: Path) -> None:
    workflow = _workflow("sp500-ingest.yml")
    step = next(
        step
        for step in workflow["jobs"]["ingest-batch"]["steps"]
        if step["name"] == "Queue next S&P 500 batch"
    )
    binary = tmp_path / "gh"
    arguments = tmp_path / "arguments"
    binary.write_text('#!/bin/bash\nprintf "%s\\n" "$@" > "$ARGUMENTS"\n')
    binary.chmod(0o755)
    subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "ARGUMENTS": str(arguments),
            "OFFSET": "0",
            "LIMIT": "10",
            "RANGE_END": "20",
            "LANE": "0",
            "FILING_LIMIT": "1",
            "ANNUAL_LIMIT": "",
            "QUARTERLY_LIMIT": "",
            "FORCE_PARSE": "false",
            "INDEX_ONLY": "false",
            "ARCHIVE_SPEC": "",
            "LANE_SPEC": "0:1:20",
            "PAID_EMBEDDING_INDEXING_ENABLED": "true",
        },
        check=True,
        capture_output=True,
        text=True,
    )
    assert arguments.exists()
    assert not any("allow_paid_indexing" in arg for arg in arguments.read_text().splitlines())
