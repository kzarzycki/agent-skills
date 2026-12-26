"""#5010: a gate step whose processes can't be listed is never reported stopped, and only its own unreaped child's
group is signalled then."""

from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path

import pytest
from approvals_harness import approvals

POPEN = subprocess.Popen  # the class: a fixture below replaces the name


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


def refuse_group_signals(monkeypatch: pytest.MonkeyPatch) -> None:
    """As a sandbox that denies `killpg` leaves it."""
    real = os.killpg

    def denied(pgid: int, sig: int) -> None:
        if sig:
            raise PermissionError("denied")
        real(pgid, sig)

    monkeypatch.setattr(os, "killpg", denied)
    monkeypatch.setattr(approvals.job_helper, "KILL_WAIT_SECONDS", 0.2)


@pytest.fixture
def steps(monkeypatch: pytest.MonkeyPatch):
    """Every check's process, killed afterwards whatever the test refused it."""
    started: list = []
    real = approvals.subprocess.Popen

    def popen(*args, **kwargs):
        started.append(real(*args, **kwargs))
        return started[-1]

    monkeypatch.setattr(approvals.subprocess, "Popen", popen)
    yield started
    for step in started:
        step.kill()
        step.wait()


@pytest.mark.parametrize("path", ["timeout", "interrupted"])
def test_a_check_that_cannot_be_signalled_is_named_and_never_waited_on_without_end(
    unlisted, monkeypatch, capsys, steps, path
) -> None:
    refuse_group_signals(monkeypatch)
    if path == "interrupted":

        def interrupted(*_, **__):
            raise KeyboardInterrupt

        monkeypatch.setattr(POPEN, "communicate", interrupted)
    began = time.monotonic()
    if path == "timeout":
        with pytest.raises(approvals.Refused, match="may still run.*did not end"):
            approvals.run_check(["sleep", "60"], budget=0.2)
    else:
        with pytest.raises(KeyboardInterrupt):
            approvals.run_check(["sleep", "60"])
        assert "may still run" in capsys.readouterr().err
    assert time.monotonic() - began < 30
    assert steps[0].poll() is None  # it does run on, as said


def test_what_survives_sigkill_is_named_and_the_check_never_waited_on_without_end(
    monkeypatch, steps
) -> None:
    helper = approvals.job_helper
    left = [helper.ProcInfo(4242, 1, 4242, "D", "stuck")]
    monkeypatch.setattr(helper, "stop_job_processes", lambda *_, **__: left)
    monkeypatch.setattr(helper, "KILL_WAIT_SECONDS", 0.2)
    with pytest.raises(approvals.Refused, match="may still run, after SIGKILL: pid 4242"):
        approvals.run_check(["sleep", "60"], budget=0.2)


def test_a_stopped_check_that_does_not_end_refuses(monkeypatch, steps) -> None:
    helper = approvals.job_helper
    monkeypatch.setattr(helper, "stop_job_processes", lambda *_, **__: [])
    monkeypatch.setattr(helper, "KILL_WAIT_SECONDS", 0.2)
    with pytest.raises(approvals.Refused, match=r"the check itself \(pid \d+\) did not end"):
        approvals.run_check(["sleep", "60"], budget=0.2)


def test_an_interrupted_check_that_does_not_end_warns_and_raises_its_own_error(
    monkeypatch, capsys, steps
) -> None:
    helper = approvals.job_helper

    def interrupted(*_, **__):
        raise KeyboardInterrupt

    monkeypatch.setattr(helper, "stop_job_processes", lambda *_, **__: [])
    monkeypatch.setattr(helper, "KILL_WAIT_SECONDS", 0.2)
    monkeypatch.setattr(POPEN, "communicate", interrupted)
    with pytest.raises(KeyboardInterrupt):
        approvals.run_check(["sleep", "60"])
    assert "the check itself" in capsys.readouterr().err
