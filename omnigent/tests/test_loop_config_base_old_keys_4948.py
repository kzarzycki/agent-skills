"""#4948: loop_config.py reads a base's .gatekeeper.yml that still holds the pre-#4755 keys under their current names,
since a PR that bumps the pack can't change that copy; the working tree's copy stays refused."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import test_omnigent_agent as base

LC = base.omnigent_agent.LOOP_CONFIG
OLD = """checks: {gate: make check}
loop: {forge_remote: origin, cap: 3}
bot: {"a[bot]": {paths: [x]}}
targets:
  dev:
    loop: {spec_required: false}
"""


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
    )


def test_the_old_base_is_read_under_the_new_names(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / ".gatekeeper.yml").write_text(OLD)
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    data, _ = LC.load_gatekeeper(tmp_path, "main")
    assert data["checks"] == {"full": "make check"} and data["land"] == {"remote": "origin"}
    assert data["bot_lanes"] == {"a[bot]": {"paths": ["x"]}}
    assert data["branches"] == {"dev": {"spec": {"required": False}}}
    assert "loop" not in data and "checks.gate: is renamed" in capsys.readouterr().err
    with pytest.raises(LC.ConfigError, match="is renamed"):
        LC.load_gatekeeper(tmp_path, working_tree=True)
