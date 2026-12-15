"""approvals.py: queue-select refuses a record it could not read instead of hiding it behind the floor (#4340)."""

from __future__ import annotations

from typing import Any

import pytest
from approvals_harness import approvals
from test_approvals_gate_steps_narrowing import project  # noqa: F401  (the fixture)


def test_an_unreadable_record_refuses_loudly_and_prints_no_floor(
    project: dict[str, Any], capsys: pytest.CaptureFixture[str]  # noqa: F811
) -> None:
    project["start"]()
    project["pr"](1)
    project["batch"](1)
    capsys.readouterr()
    unreadable = lambda head, point: (False, f"origin's record branch x {approvals.UNREADABLE}: HTTP 403")  # noqa: E731
    assert approvals.queue_select("main", record=unreadable) == 1
    out = capsys.readouterr()
    assert out.out == ""
    assert "queue-select: ERROR: PR #1" in out.err and "HTTP 403" in out.err
    assert "::error title=queue-select::" in out.err


def test_an_absent_record_still_runs_the_floor(
    project: dict[str, Any], capsys: pytest.CaptureFixture[str]  # noqa: F811
) -> None:
    project["start"]()
    project["pr"](1)
    project["batch"](1)
    capsys.readouterr()
    absent = lambda head, point: (False, "origin holds no record")  # noqa: E731
    assert approvals.queue_select("main", record=absent) == 0
    out = capsys.readouterr()
    assert "affected-tests --base" in out.out and "ERROR" not in out.err


def test_a_read_error_in_queue_recorded_says_unreadable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approvals, "narrowing", lambda: "x")

    def boom(*args: Any) -> None:
        raise OSError("HTTP 403")

    monkeypatch.setattr(approvals, "tests_record_words", boom)
    found, why = approvals.queue_recorded("a" * 40, "b" * 40)
    assert not found and approvals.UNREADABLE in why and "HTTP 403" in why
