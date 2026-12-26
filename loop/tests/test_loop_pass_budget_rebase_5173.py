"""The pass budget leaves out a pass on a head that only takes the base in since the pass before it (#5173), proved on a
real git repo by the gatekeeper's `catch_up`."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from approvals_harness import pull
from test_approvals import verdict_on
from test_loop import gk, loop, offline  # noqa: F401 - the loop tests' autouse fixture

LIMIT = loop.MAX_PASSES_DEFAULT + 1  # the budget plus its one scoped pass


def git(*args: str) -> str:
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
    return subprocess.run(
        ["git", *identity, *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(name: str, text: str) -> str:
    Path(name).write_text(text)
    git("add", name)
    git("commit", "-qm", name)
    return git("rev-parse", "HEAD")


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, str]:
    """`reviewed`, the PR's head every earlier pass read, on a base that has since moved to `tip`."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(loop, "workflow", dict)
    monkeypatch.setattr(gk, "writer", lambda _login: False)
    monkeypatch.setattr(
        gk,
        "compare",
        lambda old, new: {"behind_by": int(git("rev-list", "--count", f"{new}..{old}"))},
    )
    git("init", "-q", "-b", "main")
    commit("base.txt", "base\n")
    git("checkout", "-qb", "pr")
    reviewed = commit("change.txt", "change\n")
    git("checkout", "-q", "main")
    tip = commit("moved.txt", "moved\n")
    git("checkout", "-q", "pr")
    return {"reviewed": reviewed, "tip": tip}


def rebased(repo: dict[str, str]) -> str:
    git("rebase", "-q", "main")
    return git("rev-parse", "HEAD")


def merged(repo: dict[str, str]) -> str:
    git("merge", "-q", "--no-edit", "main")
    return git("rev-parse", "HEAD")


def fixed(repo: dict[str, str]) -> str:
    return commit("change.txt", "another change\n")


def rebased_and_edited(repo: dict[str, str]) -> str:
    rebased(repo)
    Path("change.txt").write_text("another change\n")
    git("commit", "-qa", "--amend", "--no-edit")
    return git("rev-parse", "HEAD")


def merged_and_edited(repo: dict[str, str]) -> str:
    git("merge", "-q", "--no-commit", "main")
    Path("change.txt").write_text("another change\n")
    git("commit", "-qam", "merge main")
    return git("rev-parse", "HEAD")


def over(repo: dict[str, str], commits: list[str], head: str, satisfied: str = "yes") -> str | None:
    """over_budget's answer for the pass after those on `commits`, with the PR at `head`."""
    reviews = tuple(
        verdict_on(sha, satisfied=satisfied, heading=f"Verifier (codex), pass {n}")
        for n, sha in enumerate(commits, 1)
    )
    pr = pull(body="", reviews=reviews) | {
        "headRefOid": head,
        "baseRefOid": repo["tip"],
        "baseRefName": "main",
    }
    return loop.over_budget(pr, len(commits) + 1, None)


@pytest.mark.parametrize("move", [rebased, merged])
def test_a_base_only_delta_pass_starts_past_a_spent_budget(repo, move) -> None:
    spent = [repo["reviewed"]] * LIMIT
    assert over(repo, spent, move(repo)) is None


@pytest.mark.parametrize("move", [fixed, merged_and_edited])
def test_a_code_change_delta_pass_counts_and_is_refused(repo, move) -> None:
    spent = [repo["reviewed"]] * LIMIT
    assert "past `workflow.max_passes`" in (over(repo, spent, move(repo), satisfied="no") or "")


@pytest.mark.parametrize(
    "move, refused",
    [(rebased, False), (merged, False), (rebased_and_edited, True), (merged_and_edited, True)],
)
def test_a_posted_pass_counts_only_when_it_reviewed_a_change(repo, move, refused) -> None:
    head = move(repo)
    # LIMIT passes the head contains, the first of them the delta pass on the moved head
    commits = [repo["reviewed"]] + [head] * LIMIT
    if move in (merged, merged_and_edited):  # the head still contains `reviewed`, so it counts too
        commits = commits[:-1]
    assert bool(over(repo, commits, head, satisfied="no")) is refused


# --- merge of base after a satisfied pass (#5116)


def test_over_budget_satisfied_then_base_merge_is_allowed(repo) -> None:
    spent = [repo["reviewed"]] * LIMIT
    assert over(repo, spent, merged_and_edited(repo), satisfied="yes") is None


def test_over_budget_satisfied_then_ordinary_commit_is_refused(repo) -> None:
    spent = [repo["reviewed"]] * LIMIT
    assert "past `workflow.max_passes`" in (over(repo, spent, fixed(repo), satisfied="yes") or "")


def test_over_budget_unsatisfied_then_base_merge_is_refused(repo) -> None:
    spent = [repo["reviewed"]] * LIMIT
    assert "past `workflow.max_passes`" in (
        over(repo, spent, merged_and_edited(repo), satisfied="no") or ""
    )
