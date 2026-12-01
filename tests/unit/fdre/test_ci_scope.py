import subprocess
from pathlib import Path

import pytest
from scripts.maintenance.check_ci_scope import check_local_links, docs_only


def test_only_edits_to_known_prose_can_skip_full_ci(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], text=True).strip()

    def commit() -> str:
        git("add", "-A")
        git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", "test")
        return git("rev-parse", "HEAD")

    git("init", "-q")
    readme = Path("README.md")
    readme.write_text("# Demo\n")
    Path("app.py").write_text("value = 1\n")
    base = commit()
    readme.write_text("# Guide\n")
    prose = commit()
    assert docs_only(base, prose)
    assert not docs_only("0" * 40, prose)
    git("mv", "app.py", "CONTRIBUTING.md")
    mixed = commit()
    assert not docs_only(base, mixed)
    readme.unlink()
    assert not docs_only(mixed, commit())


def test_prose_links_require_an_existing_section(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("README.md").write_text("[Setup](CONTRIBUTING.md#local-setup)\n")
    guide = Path("CONTRIBUTING.md")
    guide.write_text("## Local setup\n")
    check_local_links()
    guide.write_text("## Installation\n")
    with pytest.raises(SystemExit, match="missing heading"):
        check_local_links()
