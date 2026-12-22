"""A loop.yml still holding a key that moved out of `loop:` loads; `check` still refuses it (#4964)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from test_loop_config_targets import LC, SCRIPT

OLD = "loop:\n  ignore_branches: [spike/*]\n  cap: 3\n"


def repo_with(tmp_path: Path, text: str) -> tuple[Path, Path]:
    home, root = tmp_path / "home", tmp_path / "repo"
    home.mkdir()
    (root / ".agents").mkdir(parents=True)
    (root / ".agents" / "loop.yml").write_text(text)
    return home, root


def test_an_ordinary_read_skips_moved_keys_with_one_line_each(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home, root = repo_with(tmp_path, OLD)
    LC.load_config(root, home=home)
    LC.load_config(root, home=home)
    said = [line for line in capsys.readouterr().err.splitlines() if line.startswith("ignored: ")]
    assert len(said) == 2
    assert "loop.ignore_branches moved to .agents/guards.yml" in said[0]
    assert "loop.cap moved to .agents/loop.yml's `workflow.max_passes`" in said[1]


def test_check_still_refuses_both(tmp_path: Path) -> None:
    home, root = repo_with(tmp_path, OLD)
    run = subprocess.run(
        ["uv", "run", "-q", "--script", str(SCRIPT), "check", "--repo", str(root)],
        capture_output=True,
        check=False,
        text=True,
        env={**os.environ, "HOME": str(home)},
    )
    assert run.returncode != 0
    assert "loop.ignore_branches moved to" in run.stdout + run.stderr
    assert "loop.cap moved to" in run.stdout + run.stderr
