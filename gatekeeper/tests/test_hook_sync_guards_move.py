"""hook_sync.py moves a pre-push hook that names a guard script the gatekeeper no longer ships (#4756): to the `guards`
package's copy where it is installed, never dropped, since dropping the entry would turn the push guard off."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml

SCRIPT = Path(__file__).resolve().parents[1] / "skills/gatekeeper/scripts/hook_sync.py"
OLD = ".agents/skills/gatekeeper/scripts"
NEW = ".agents/skills/guards/scripts"
CONFIG = """\
repos:
  - repo: local
    hooks:
      - id: push_merge_guard
        name: push_merge_guard
        entry: python3 {old}/push_merge_guard.py --git-pre-push
        language: system
        stages: [pre-push]
      - id: hold_guard
        name: hold_guard
        entry: python3 {old}/hold_guard.py --git-pre-push
        language: system
        stages: [pre-push]
"""


def run(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def project(tmp_path: Path, installed: bool) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    if installed:
        (root / NEW).mkdir(parents=True)
        for name in ("push_merge_guard.py", "hold_guard.py"):
            (root / NEW / name).write_text("import sys\nsys.exit(0)\n")
    (root / ".pre-commit-config.yaml").write_text(CONFIG.format(old=OLD))
    return root


def test_a_pre_push_entry_naming_the_gatekeepers_guard_moves_to_guards(tmp_path: Path) -> None:
    root = project(tmp_path, installed=True)
    assert run(root, "--check").returncode == 1  # a change is due
    done = run(root)
    assert done.returncode == 0, done.stderr
    entries = [
        h["entry"]
        for repo in yaml.safe_load((root / ".pre-commit-config.yaml").read_text())["repos"]
        for h in repo["hooks"]
    ]
    assert entries == [
        f"python3 {NEW}/push_merge_guard.py --git-pre-push",
        f"python3 {NEW}/hold_guard.py --git-pre-push",
    ]
    assert run(root, "--check").returncode == 0  # a second run changes nothing
