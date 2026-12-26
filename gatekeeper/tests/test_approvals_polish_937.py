"""approvals.py: a landing-lock push whose refusal is not the whole story (#950, #1080)."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest
from approvals_harness import (
    approvals,
    git_in,
    lands,  # noqa: F401
)
from test_approvals_landing_pr import held_by

REF, NAME = approvals.LOCK.format("main"), "loop-landing/main"
TAKEN = f"the landing lock {NAME} was already taken by another land: nothing to release"


def refusing(monkeypatch: pytest.MonkeyPatch, *, lands_anyway: bool) -> list[str]:
    """Every lock push answers the proxy's refusal, after it reached origin or without; returns the pushes."""
    pushes: list[str] = []
    run = subprocess.run

    def pushing(args: Any, *rest: Any, **kw: Any) -> Any:
        if isinstance(args, list) and args[:2] == ["git", "push"] and args[-1].endswith(f":{REF}"):
            pushes.append(args[-1])
            if lands_anyway:
                assert run(args, *rest, **kw).returncode == 0
            return subprocess.CompletedProcess(args, 1, "", "Cannot update this protected ref")
        return run(args, *rest, **kw)

    monkeypatch.setattr(approvals.subprocess, "run", pushing)
    return pushes


def test_a_lock_push_reported_refused_that_origin_holds_is_done(
    lands: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pushes = refusing(monkeypatch, lands_anyway=True)
    held: list[str] = []
    assert approvals.locked("main", held, 7)
    assert approvals.unlock("main", held[-1]).returncode == 0
    assert len(pushes) == 2 and lands["lock"]() == ""
    assert "another land holds" not in capsys.readouterr().out


def test_a_lock_push_origin_never_took_stays_refused(
    lands: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    refusing(monkeypatch, lands_anyway=False)
    with pytest.raises(approvals.Refused, match="Cannot update this protected ref"):
        approvals.locked("main", [], 7)


@pytest.mark.parametrize("freed", [False, True], ids=["held", "freed-again"])
def test_a_release_after_another_land_took_the_lock_says_so(
    lands: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    freed: bool,
) -> None:
    lands["open"](7, {"7.txt": "7\n"})

    def taken(*_args: Any) -> None:
        theirs = held_by(lands, "pid 1, PR #9", 0)
        if freed:
            assert approvals.unlock("main", theirs).returncode == 0

    monkeypatch.setattr(approvals, "merges", taken)
    _, lines = lands["land"]("7")
    assert lines[-1] == TAKEN
    assert not any("was not released" in line for line in lines)


@pytest.mark.parametrize("readable", [True, False], ids=["still-ours", "origin-unreadable"])
def test_a_release_refused_for_another_reason_still_prints_the_error(
    lands: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    readable: bool,
) -> None:
    lands["open"](7, {"7.txt": "7\n"})

    def down(*_args: Any) -> None:
        refusing(monkeypatch, lands_anyway=False)
        if not readable:
            monkeypatch.setattr(approvals, "lock_tip", lambda _base: None)

    monkeypatch.setattr(approvals, "merges", down)
    _, lines = lands["land"]("7")
    assert lines[-1] == (
        f"the landing lock {NAME} was not released: Cannot update this protected ref"
    )
    assert git_in(lands["origin"], "log", "-1", "--format=%s", REF).startswith(approvals.HELD)
