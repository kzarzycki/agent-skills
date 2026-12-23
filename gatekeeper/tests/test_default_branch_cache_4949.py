"""The gate reads the default branch per step and per tracked path: GitHub is asked at most once per checkout, and not
at all where git can name it (#4949)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals

VIEW = ("repo", "view", "--json", "defaultBranchRef", "--jq", ".defaultBranchRef.name")


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Every `gh repo view` the adapter makes."""
    calls: list[tuple[str, ...]] = []

    def gh(*args: str, data: str | None = None) -> str:
        assert args == VIEW
        calls.append(args)
        return "main\n"

    monkeypatch.setattr(approvals.github, "gh", gh)
    monkeypatch.setattr(approvals.github, "_rest_only", False)
    return calls


def hot_paths(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What `local-ci --record` reads the default branch in, run twice as two steps do: stale_copy, over every
    gatekeeper copy, and live_input_keys. The refs each read."""
    read: list[str] = []
    real = approvals.git

    def git(*args: str) -> str:
        if "show" in args:
            read.append(args[-1])
            return ""
        return real(*args)

    monkeypatch.setattr(approvals, "git", git)
    monkeypatch.setattr(approvals, "toplevel", lambda: Path("."))
    monkeypatch.setattr(approvals, "gate_plan", lambda: [{"paths": ["app.py"]}])
    monkeypatch.setattr(approvals, "tree_of", lambda ref: read.append(ref))
    for _ in range(2):
        assert approvals.stale_copy() is None
        assert approvals.live_input_keys(set()) is None
    return read


def test_github_is_asked_once_where_git_names_no_default_branch(
    asked: list[tuple[str, ...]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)  # no checkout: git can name no default branch
    for _ in range(3):
        assert approvals.default_branch() == "main"
    read = hot_paths(monkeypatch)
    assert len(read) == 2 * (len(approvals.GATEKEEPER_COPIES) + 1)
    assert all(ref.startswith("origin/main") for ref in read)
    assert len(asked) == 1


def test_github_is_never_asked_where_the_clone_records_origin_head(
    asked: list[tuple[str, ...]], stale_head: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale_head.cut()  # origin out of reach, so only the recorded origin/HEAD answers
    monkeypatch.chdir(stale_head.repo)
    for _ in range(3):
        assert approvals.default_branch() == "main"
    assert all(ref.startswith("origin/main") for ref in hot_paths(monkeypatch))
    assert asked == []


def test_each_checkout_is_asked_for_its_own(
    asked: list[tuple[str, ...]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        monkeypatch.chdir(tmp_path / name)
        approvals.github.default_branch()
        approvals.github.default_branch()
    assert len(asked) == 2
