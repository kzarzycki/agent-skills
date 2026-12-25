"""#4991: in a linked worktree loop.py reads the main checkout's gitignored `.agents/loop.local.yml` below the
worktree's own, key by key, on a real `git worktree add` worktree."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest
from approvals_harness import approvals
from test_loop import loop

LOOP_CONFIG = (
    Path(__file__).resolve().parents[2]
    / "agents/skills/orchestrating-agents/scripts/loop_config.py"
)


def write(root: Path, text: str, name: str = "loop.local.yml") -> None:
    (root / ".agents").mkdir(exist_ok=True)
    (root / ".agents" / name).write_text(text)


@pytest.fixture
def trees(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """A main checkout and a linked worktree of it, the one loop.py runs in, with a home of its own."""
    main, tree, home = tmp_path / "main", tmp_path / "wt", tmp_path / "home"
    main.mkdir()
    home.mkdir()
    git = ["git", "-C", str(main), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    for args in (
        ["init", "-q", "-b", "main"],
        ["commit", "-q", "--allow-empty", "-m", "one"],
        ["worktree", "add", "-q", "-b", "feature", str(tree)],
    ):
        subprocess.run([*git, *args], check=True, capture_output=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(loop, "gatekeeper", approvals)
    monkeypatch.setattr(approvals, "toplevel", lambda: tree)
    return main, tree


def test_worktree_local_layer_the_main_checkouts_workflow_applies_and_the_worktrees_own_wins(
    trees: tuple[Path, Path],
) -> None:
    main, tree = trees
    write(tree, "workflow: {max_passes: 3, session_field_id: 8}\n", "loop.yml")
    write(main, "workflow: {max_passes: 5, session_required: true}\n")
    assert loop.workflow() == {"max_passes": 5, "session_field_id": 8, "session_required": True}
    write(tree, "workflow: {max_passes: 7}\n")
    assert loop.max_passes() == 7
    assert loop.session_opted_in() is True  # key by key


@pytest.mark.parametrize("without_config", [False, True])
def test_worktree_local_layer_the_main_checkouts_stage_skills_apply(
    trees: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, without_config: bool
) -> None:
    main, tree = trees
    if without_config:
        monkeypatch.setattr(loop, "found", lambda _skill: None)
    write(tree, "workflow:\n  stage_skills: {plan: repo-plans, build: repo-build}\n", "loop.yml")
    write(main, "workflow:\n  stage_skills: {plan: main-plans, test: main-test}\n")
    write(tree, "workflow:\n  stage_skills: {test: own-test, build: }\n")
    assert loop.stage_skills() == {"plan": "main-plans", "build": "repo-build", "test": "own-test"}


@pytest.mark.parametrize(
    ("text", "main"),
    [
        ("gitdir: /a/main/.git/worktrees/wt\n", "/a/main"),
        ("gitdir: ../main/.git/worktrees/wt\n", "main"),
        ("gitdir: /a/bare.git/worktrees/wt\n", None),
        ("gitdir: ../main/.git/modules/sub\n", None),
        ("gitdir: /\n", None),
        ("nonsense\n", None),
        (None, None),  # a main checkout: .git is a folder
    ],
)
def test_worktree_local_layer_loop_and_loop_config_find_the_same_main_checkout(
    tmp_path: Path, text: str | None, main: str | None
) -> None:
    spec = importlib.util.spec_from_file_location("loop_config_worktree_4991", LOOP_CONFIG)
    assert spec and spec.loader
    config = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(config)
    root = tmp_path / "wt"
    root.mkdir()
    if text is None:
        (root / ".git").mkdir()
    else:
        (root / ".git").write_text(text)
    expected = tmp_path / main if main else None
    assert loop.main_checkout(root) == config.main_checkout(root) == expected
