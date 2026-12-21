"""hook_sync.py refuses, and keeps the hook, when a guard script exists only in a native plugin install (#4922): dropping
a pre-push hook because `.agents/skills/guards/` is absent would turn the push guard off without a word."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills/gatekeeper/scripts/hook_sync.py"
GONE = ".agents/skills/guards/scripts"
NATIVE = ".agents/plugins/guards/skills/guards/scripts"
CONFIG = f"""\
repos:
  - repo: local
    hooks:
      - id: push_merge_guard
        name: push_merge_guard
        entry: python3 {GONE}/push_merge_guard.py --git-pre-push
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


def project(tmp_path: Path, native: bool, old_package: str = "guards") -> Path:
    root = tmp_path / "project"
    root.mkdir()
    if native:
        (root / NATIVE).mkdir(parents=True)
        (root / NATIVE / "push_merge_guard.py").write_text("import sys\nsys.exit(0)\n")
    (root / ".pre-commit-config.yaml").write_text(CONFIG.replace("/guards/", f"/{old_package}/"))
    return root


def test_a_pre_push_hook_is_kept_and_refused_when_guards_is_a_native_plugin(
    tmp_path: Path,
) -> None:
    root = project(tmp_path, native=True)
    before = (root / ".pre-commit-config.yaml").read_text()
    for args in ((), ("--check",)):
        done = run(root, *args)
        assert done.returncode == 1
        assert f"{NATIVE}/push_merge_guard.py" in done.stderr
        assert "native plugin" in done.stderr
        assert "(no package ships it)" not in done.stdout
    assert (root / ".pre-commit-config.yaml").read_text() == before


def test_the_refusal_covers_the_gatekeepers_old_guard_path(tmp_path: Path) -> None:
    root = project(tmp_path, native=True, old_package="gatekeeper")
    done = run(root)
    assert done.returncode == 1
    assert "native plugin" in done.stderr
    assert "push_merge_guard" in (root / ".pre-commit-config.yaml").read_text()


def test_a_json_hook_entry_is_kept_and_refused_the_same_way(tmp_path: Path) -> None:
    root = project(tmp_path, native=True)
    settings = root / ".claude/settings.json"
    settings.parent.mkdir()
    command = f"python3 {GONE}/push_merge_guard.py"
    settings.write_text(
        json.dumps(
            {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": command}]}]}}
        )
    )
    done = run(root)
    assert done.returncode == 1
    assert "native plugin" in done.stderr
    assert command in settings.read_text()


def test_a_hook_naming_a_script_no_install_has_is_still_dropped(tmp_path: Path) -> None:
    root = project(tmp_path, native=False)
    done = run(root)
    assert done.returncode == 0, done.stderr
    assert "no package ships it" in done.stdout
    assert "push_merge_guard" not in (root / ".pre-commit-config.yaml").read_text()
