"""A failed `mise run agent-sync --frozen` leaves the tree as it found it (#3230).

The task's own script from mise.toml runs, under the shell mise runs it with, in a scratch repo where a fake `apm`
rewrites the lock, deletes a deployed skill and adds an untracked one, as apm 0.30.0 did to a clean checkout.
"""

from __future__ import annotations

import os
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = tomllib.loads((ROOT / "mise.toml").read_text())["tasks"]["agent-sync"]["run"]

# `install` drifts the agent configuration; FAKE_APM_FAIL=<subcommand> makes that one exit 1.
FAKE_APM = """#!/bin/sh
if [ "$1" = install ]; then
  echo drifted >> apm.lock.yaml
  rm .agents/skills/sibling/SKILL.md
  mkdir -p .claude/skills/new && echo new > .claude/skills/new/SKILL.md
fi
[ "$1" = "${FAKE_APM_FAIL:-}" ] && exit 1
exit 0
"""


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    files = {
        "apm.yml": "name: consumer\ntargets:\n- claude\n- codex\n",
        "apm.lock.yaml": "lockfile_version: '2'\n",
        ".agents/skills/sibling/SKILL.md": "sibling\n",
        ".claude/skills/sibling/SKILL.md": "sibling\n",
        ".gitignore": ".claude/settings.local.json\n",
        "notes.md": "committed\n",
    }
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "init")
    # what the owner had in the tree before the run: an edit outside the agent configuration, an ignored file inside it
    (repo / "notes.md").write_text("work in progress\n")
    (repo / ".claude/settings.local.json").write_text("{}\n")
    return repo


def _frozen(repo: Path, fail: str = "", apm: str = FAKE_APM) -> subprocess.CompletedProcess[str]:
    bin_dir = repo.parent / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "apm").write_text(apm)
    (bin_dir / "apm").chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "usage_frozen": "true",
        "FAKE_APM_FAIL": fail,
    }
    return subprocess.run(
        ["sh", "-o", "errexit", "-c", SCRIPT],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _status(repo: Path) -> str:
    return _git(repo, "status", "--porcelain=v1", "--untracked-files=all", "--ignored")


@pytest.mark.parametrize("fail", ["", "install", "audit"])
def test_a_failed_frozen_run_leaves_the_tree_as_found(repo: Path, fail: str) -> None:
    before = _status(repo)

    done = _frozen(repo, fail)

    assert done.returncode == 1, done.stderr
    if not fail:
        assert "frozen agent configuration changed" in done.stderr
    assert "back at HEAD" in done.stderr
    assert _status(repo) == before
    assert (repo / "notes.md").read_text() == "work in progress\n"


def test_a_dirty_agent_configuration_is_refused_and_kept(repo: Path) -> None:
    """The restore puts the paths back at HEAD, so it must never run on a tree that did not start there."""
    (repo / "apm.lock.yaml").write_text("an edit of the owner's\n")
    before = _status(repo)

    done = _frozen(repo)

    assert done.returncode == 1
    assert "frozen agent configuration changed" in done.stderr
    assert "back at HEAD" not in done.stderr
    assert _status(repo) == before
    assert (repo / "apm.lock.yaml").read_text() == "an edit of the owner's\n"


def test_a_frozen_run_that_passes_restores_nothing(repo: Path) -> None:
    done = _frozen(repo, apm="#!/bin/sh\nexit 0\n")

    assert done.returncode == 0, done.stderr
    assert "back at HEAD" not in done.stderr
