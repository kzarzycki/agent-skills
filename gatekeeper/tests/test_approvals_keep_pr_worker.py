"""approvals.py: land starts no agent runner command; a merged PR's `ok` land event is what the runner's supervisor
finishes its kept --pr workers on (#943, #4682)."""

from __future__ import annotations

import re
import subprocess
from typing import Any

import pytest
from approvals_harness import (
    approvals,
    lands,  # noqa: F401
)


def test_a_land_that_merged_the_pr_ends_its_event_and_starts_no_runner_command(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    ended: list[int] = []
    started: list[str] = []
    real_ended, real_popen = approvals.land_ended, subprocess.Popen

    def ends(pull: dict[str, Any]) -> None:
        ended.append(pull["number"])
        real_ended(pull)

    def popen(argv: Any, *a: Any, **k: Any) -> Any:
        started.append(" ".join(map(str, argv)) if isinstance(argv, (list, tuple)) else str(argv))
        return real_popen(argv, *a, **k)

    monkeypatch.setattr(approvals, "land_ended", ends)
    monkeypatch.setattr(approvals.subprocess, "Popen", popen)
    code, lines = lands["land"]("7")
    assert code == 0, lines
    assert lands["merged"]() == ["7"] and ended == [7]
    # the runner verbs land used to start (`own-pr`, `reap --merged`) are its supervisor's now
    assert started and not [cmd for cmd in started if re.search(r"\s(own-pr|reap)(\s|$)", cmd)]


def test_a_land_that_merged_nothing_ends_no_event(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    ended: list[int] = []
    monkeypatch.setattr(approvals, "land_ended", lambda pull: ended.append(pull["number"]))
    monkeypatch.setattr(
        approvals, "landable", lambda *_: approvals.Verdict((approvals.WAITING, True))
    )
    assert lands["land"]("7")[0] == approvals.WAITING
    assert ended == []
