"""The cap counts only the verifier passes on commits the PR's head contains (#4629): a force-push onto a reused PR
(a Renovate group bump) replaces the change earlier passes reviewed, so the count restarts."""

from __future__ import annotations

from pathlib import Path

import pytest
from approvals_harness import HEAD, approvals, pull
from test_approvals import verdict_on

CAP = approvals.cap(None)
GONE = "b" * 40


def over(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, on_head: int, off_head: int, body: str = ""
) -> str | None:
    """over_cap's answer for the next pass of a PR with `off_head` passes on commits the head lacks, then `on_head` on it."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(approvals, "writer", lambda _login: False)
    kept = {HEAD.lower()}
    monkeypatch.setattr(
        approvals, "compare", lambda base, _head: {"behind_by": 0 if base in kept else 2}
    )
    reviews = tuple(
        verdict_on(GONE if n <= off_head else HEAD, heading=f"Verifier (codex), pass {n}")
        for n in range(1, off_head + on_head + 1)
    )
    pr = pull(body=body, reviews=reviews)
    return approvals.over_cap(pr, off_head + on_head + 1, None)


def test_over_cap_passes_on_replaced_commits_restart_the_count(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert over(monkeypatch, tmp_path, on_head=1, off_head=CAP) is None


def test_over_cap_passes_on_the_heads_ancestors_still_hit_the_cap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert "past the cap" in (over(monkeypatch, tmp_path, on_head=CAP + 1, off_head=0) or "")


def test_over_cap_a_cap_line_still_lets_it_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert over(monkeypatch, tmp_path, on_head=CAP + 1, off_head=0, body="Cap: #9\n") is None


def test_over_cap_a_commit_github_cannot_compare_counts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def broken(*_a: object) -> dict:
        raise RuntimeError("404")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(approvals, "writer", lambda _login: False)
    monkeypatch.setattr(approvals, "compare", broken)
    reviews = tuple(
        verdict_on(GONE, heading=f"Verifier (codex), pass {n}") for n in range(1, CAP + 2)
    )
    assert "past the cap" in (
        approvals.over_cap(pull(body="", reviews=reviews), CAP + 2, None) or ""
    )
