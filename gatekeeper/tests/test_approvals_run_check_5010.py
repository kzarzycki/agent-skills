"""#5010: a gate step whose processes can't be listed is never reported stopped, and only its own unreaped child's
group is signalled then."""

from __future__ import annotations

import os
import signal
import time
from pathlib import Path

import pytest
from approvals_harness import approvals


@pytest.fixture
def unlisted(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    """No listing answers; returns the signals sent to a group (signal 0, a question, aside)."""
    helper = approvals.job_helper

    def refused(*_, **__):
        raise helper.ListingError("ps refused")

    monkeypatch.setattr(helper, "inspect_job_processes", refused)
    sent: list[tuple] = []
    real = os.killpg

    def killpg(pgid: int, sig: int) -> None:
        if sig:
            sent.append((pgid, sig))
        real(pgid, sig)

    monkeypatch.setattr(os, "killpg", killpg)
    return sent


def member(path: Path) -> int:
    end = time.monotonic() + 10
    while not (path.is_file() and path.read_text().strip()):
        assert time.monotonic() < end
        time.sleep(0.02)
    return int(path.read_text())


def test_a_timeout_kills_the_checks_own_group_and_says_the_rest_may_run(unlisted) -> None:
    with pytest.raises(approvals.Refused, match="may still run, since they can't be listed"):
        approvals.run_check(["sleep", "60"], budget=0.2)
    assert [sig for _, sig in unlisted] == [signal.SIGKILL]


def test_a_group_whose_leader_is_reaped_is_not_signalled(unlisted, tmp_path: Path) -> None:
    pid_file = tmp_path / "member"
    try:
        with pytest.raises(approvals.Refused, match="may still run"):
            approvals.run_check(["sh", "-c", f"sleep 60 & echo $! > {pid_file}"], budget=0.5)
        assert unlisted == []
        os.kill(member(pid_file), 0)  # still there, and said to be
    finally:
        os.kill(member(pid_file), signal.SIGKILL)


def test_an_interrupted_check_raises_its_own_error_and_says_what_was_left(
    unlisted, monkeypatch, capsys
) -> None:
    def interrupted(*_, **__):
        raise KeyboardInterrupt

    monkeypatch.setattr(approvals.job_helper, "wait_for_group_exit", interrupted)
    with pytest.raises(KeyboardInterrupt):
        approvals.run_check(["true"])
    assert "may still run" in capsys.readouterr().err
    assert unlisted == []
