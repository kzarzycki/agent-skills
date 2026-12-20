"""The cap counts only the verifier passes on commits the PR's head contains (#4629): a force-push onto a reused PR
(a Renovate group bump) replaces the change earlier passes reviewed, so the count restarts."""

from __future__ import annotations

from pathlib import Path

import pytest
from approvals_harness import HEAD, approvals, pull
from test_approvals import add, loop_md, verdict_on

CAP = approvals.cap(None)
GONE = "d" * 40


ANC = "c" * 40
AUTHOR = "Closes #12.\n\nImpl: cc/sonnet-5.5/high · Session: https://x/c/1\n"


def over(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    passes: list[tuple[str, str]],
    body: str = "",
    setting: str = "",
) -> str | None:
    """over_cap's answer for the pass after `passes` (each a reviewed commit and family): HEAD is the head, ANC one of its
    ancestors, GONE a commit a force-push replaced."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(approvals, "writer", lambda _login: False)
    behind = {ANC: 0, GONE: 2}
    monkeypatch.setattr(approvals, "compare", lambda base, _head: {"behind_by": behind[base]})
    reviews = tuple(
        verdict_on(commit, heading=f"Verifier ({family}), pass {n}")
        for n, (commit, family) in enumerate(passes, 1)
    )
    loop = add(loop_md(), "verifier", setting) if setting else loop_md()
    return approvals.over_cap(pull(body=AUTHOR + body, reviews=reviews), len(passes) + 1, loop)


CODEX = "codex/terra-6.1/med"


def test_over_cap_passes_on_replaced_commits_restart_the_count(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert over(monkeypatch, tmp_path, [(GONE, CODEX)] * CAP + [(HEAD, CODEX)]) is None


def test_over_cap_every_replaced_pass_leaves_the_count(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    replaced = [(GONE, CODEX)] * CAP
    assert over(monkeypatch, tmp_path, replaced + [(ANC, CODEX)] * CAP) is None
    assert "past the cap" in (
        over(monkeypatch, tmp_path, replaced + [(ANC, CODEX)] * (CAP + 1)) or ""
    )


def test_over_cap_passes_on_the_heads_ancestors_still_hit_the_cap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ancestors = [(ANC, CODEX)] * (CAP + 1)
    assert "past the cap" in (over(monkeypatch, tmp_path, ancestors) or "")
    assert over(monkeypatch, tmp_path, ancestors, body="Cap: #9\n") is None


def test_over_cap_a_replaced_pass_is_not_discounted_twice(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Under `cross_family: required` a replaced same-family pass leaves the count once, not as a replaced and an unlandable one."""
    passes = [(GONE, "claude, same-family")] + [(ANC, CODEX)] * CAP + [(ANC, CODEX)]
    found = over(monkeypatch, tmp_path, passes, setting="cross_family: required\n")
    assert "past the cap" in (found or "")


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
