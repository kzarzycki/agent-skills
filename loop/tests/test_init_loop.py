"""#4598: init_loop.py scaffolds the loop's own files for rungs 2 and 3, additively and fail-closed."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "loop/skills/engineering-loop/scripts/init_loop.py"
LOOP_CONFIG = ROOT / "agents/skills/orchestrating-agents/scripts/loop_config.py"
FILES = (".agents/loop.yml", ".agents/loop.md")


def init(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["uv", "run", str(INIT), *args, "--repo", str(repo)],
        capture_output=True,
        text=True,
        check=False,
    )


def snapshot(repo: Path) -> dict[str, str]:
    return {f: (repo / f).read_text() for f in FILES if (repo / f).exists()}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    work = tmp_path / "work"
    (work / ".agents/skills/runner/scripts").mkdir(parents=True)
    shutil.copy(LOOP_CONFIG, work / ".agents/skills/runner/scripts/loop_config.py")
    return work


@pytest.mark.parametrize("rung", ["2", "3", "solo", "team"])
def test_a_fresh_repo_scaffolds_and_validates(repo: Path, rung: str) -> None:
    assert init(repo, "--rung", rung).returncode == 0
    checked = init(repo, "--rung", rung, "--check")
    assert checked.returncode == 0 and "ok: loop_config.py check" in checked.stdout, checked.stdout


def test_team_adds_the_backend(repo: Path) -> None:
    init(repo, "--rung", "2")
    assert "backend" not in (repo / ".agents/loop.yml").read_text()
    init(repo, "--rung", "3")
    assert "backend: native" in (repo / ".agents/loop.yml").read_text()


def test_upgrading_keeps_what_the_repo_set(repo: Path) -> None:
    (repo / ".agents/loop.yml").write_text(
        "# mine\nbackend: omnigent\nworkflow:\n  max_passes: 5  # mine\n"
    )
    (repo / ".agents/loop.md").write_text("# mine\n")
    for rung in ("2", "3"):
        assert init(repo, "--rung", rung, "--allow-downgrade").returncode == 0
    text = (repo / ".agents/loop.yml").read_text()
    assert "# mine" in text and "backend: omnigent" in text and "max_passes: 5  # mine" in text
    assert (repo / ".agents/loop.md").read_text() == "# mine\n"


@pytest.mark.parametrize("rung", ["2", "3"])
def test_rerunning_a_rung_changes_nothing(repo: Path, rung: str) -> None:
    init(repo, "--rung", rung)
    before = snapshot(repo)
    done = init(repo, "--rung", rung)
    assert done.returncode == 0 and "nothing to change" in done.stdout
    assert snapshot(repo) == before


def test_a_lower_rung_refuses_unless_allowed(repo: Path) -> None:
    init(repo, "--rung", "3")
    before = snapshot(repo)
    refused = init(repo, "--rung", "2")
    assert refused.returncode == 1 and "downgrade" in refused.stderr
    assert init(repo, "--rung", "2", "--allow-downgrade").returncode == 0
    assert snapshot(repo) == before


def test_dry_run_writes_nothing(repo: Path) -> None:
    assert "would write: .agents/loop.yml" in init(repo, "--rung", "3", "--dry-run").stdout
    assert snapshot(repo) == {}


@pytest.mark.parametrize("bad", ["- a\n", "key: [unclosed\n"])
def test_a_malformed_file_refuses_and_touches_nothing(repo: Path, bad: str) -> None:
    (repo / ".agents/loop.yml").write_text(bad)
    done = init(repo, "--rung", "3")
    assert done.returncode == 1 and "nothing written" in done.stderr
    assert snapshot(repo) == {".agents/loop.yml": bad}


def test_rung_one_has_no_loop_file(repo: Path) -> None:
    assert init(repo, "--rung", "1").returncode == 2
