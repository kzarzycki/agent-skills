"""#5285: `loop.py ask-guard` flags a turn that ends `USER NEEDED` with no open ask, without Omnigent."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LOOP = ROOT / "loop/skills/engineering-loop/scripts/loop.py"
ASK = ROOT / "gatekeeper/skills/gatekeeper/scripts/ask.py"


@pytest.fixture
def work(tmp_path: Path) -> Path:
    """A local-tracker checkout, so the asks are read from its ticket with no forge."""
    folder = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "-b", "main", str(folder)], check=True)
    (folder / ".gatekeeper.yml").write_text("tracker: local\n")
    (folder / "ticket.md").write_text("# 01\n")
    return folder


def run(work: Path, script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "HOME": str(work.parent / "home")}
    return subprocess.run(
        [sys.executable, "-B", str(script), *args],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def guard(work: Path, last: str) -> subprocess.CompletedProcess[str]:
    (work / "last.txt").write_text(last)
    return run(work, LOOP, "ask-guard", "last.txt")


def test_user_needed_with_no_open_ask_is_flagged_until_one_is_opened(work: Path) -> None:
    flagged = guard(work, "Built it.\n\nUSER NEEDED: set the token.\n")
    assert flagged.returncode == 1 and "missed ask" in flagged.stdout
    opened = run(work, ASK, "open", "--kind", "owner_step", "--ref", "ticket.md")
    assert opened.returncode == 0, opened.stderr
    passed = guard(work, "USER NEEDED: set the token.\n")
    assert passed.returncode == 0, passed.stdout + passed.stderr


@pytest.mark.parametrize("last", ["DONE: merged.\n", "> USER NEEDED: quoted\nSTILL WORKING: CI\n"])
def test_another_ending_needs_no_ask(work: Path, last: str) -> None:
    assert guard(work, last).returncode == 0
