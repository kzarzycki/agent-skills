"""scripts/loop.py brief names the reviewed checkout's own verifier.md and acceptance.py, not the running script's (#3429)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from test_loop import loop
from test_loop_brief_2870 import clone, git, stand_in  # noqa: F401  (clone is a fixture)

ROLE = Path("loop/skills/engineering-loop/verifier.md")
PROTOCOL = Path("loop/skills/verify/SKILL.md")
RUNNER = Path("loop/skills/engineering-loop/scripts/acceptance.py")


def other_checkout(tmp_path: Path) -> tuple[Path, Path]:
    """A second checkout of the repo (the one the running script sits in), as fake files of this pack's layout."""
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q", "-b", "main")
    for rel in (ROLE, PROTOCOL, RUNNER):
        (other / rel).parent.mkdir(parents=True, exist_ok=True)
        (other / rel).write_text("other\n")
    return other, other / "loop/skills/engineering-loop/scripts/loop.py"


def run_from(monkeypatch: pytest.MonkeyPatch, other: Path, script: Path) -> None:
    monkeypatch.setattr(loop, "__file__", str(script))
    monkeypatch.setattr(
        loop.gatekeeper,
        "__file__",
        str(other / "loop/skills/engineering-loop/scripts/gatekeeper.py"),
    )


def test_the_reviewed_worktrees_own_files_are_named(
    clone: tuple[Path, str, str],  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    work, base, head = clone
    for rel in (ROLE, PROTOCOL, RUNNER):
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        (work / rel).write_text("mine\n")
    other, script = other_checkout(tmp_path)
    stand_in(monkeypatch, base, head, "Closes #3429\nSpec deviations: none\n")
    run_from(monkeypatch, other, script)
    assert loop.brief(7, None, []) == 0
    out = capsys.readouterr().out
    assert f"following {ROLE}." in out
    assert f"read `{PROTOCOL}` as a file" in out
    assert f"- Acceptance tests: uv run {RUNNER} 2870" in out
    assert str(other) not in out and "../other" not in out


def test_far_maps_into_the_tree_and_does_not_raise(
    clone: tuple[Path, str, str],  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, base, head = clone
    other, script = other_checkout(tmp_path)
    stand_in(monkeypatch, base, head, "Closes #3429\nSpec deviations: none\n")
    run_from(monkeypatch, other, script)
    assert loop.brief(7, None, [], far=Path("/abs")) == 0
    out = capsys.readouterr().out
    assert f"following /abs/tmp/loop/pr7-v1-tree/{ROLE}." in out
    assert f"/abs/tmp/loop/pr7-v1-tree/{PROTOCOL}" not in out
    assert "read your installed `verify/SKILL.md` as a file" in out
    assert f"uv run /abs/tmp/loop/pr7-v1-tree/{RUNNER} 2870" in out


def test_a_reviewed_tree_without_the_files_gets_the_scripts_own_copy(
    clone: tuple[Path, str, str],  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, base, head = clone
    other, script = other_checkout(tmp_path)
    stand_in(monkeypatch, base, head, "Closes #3429\nSpec deviations: none\n")
    run_from(monkeypatch, other, script)
    assert loop.brief(7, None, []) == 0
    out = capsys.readouterr().out
    assert f"following {os.path.relpath(other / ROLE)}." in out
    assert f"read `{os.path.relpath(other / PROTOCOL)}` as a file" in out
    assert f"uv run {os.path.relpath(other / RUNNER)} 2870" in out
