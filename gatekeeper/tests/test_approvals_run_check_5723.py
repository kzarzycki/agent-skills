"""#5723: a check that has exited never waits for what it left running past a short grace: the leftovers are named and
stopped, and the check's own exit code stands, whatever `timeouts.run` leaves of its budget."""

from __future__ import annotations

import contextlib
import os
import signal
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from approvals_harness import approvals

# leaves a `sleep` in a session of its own, as a daemon does, so only AGENT_JOB_ID ties it to the check
LEAVES = """
import subprocess, sys
from pathlib import Path
child = subprocess.Popen(["sleep", sys.argv[2]], start_new_session=True)
Path(sys.argv[1]).write_text(str(child.pid))
sys.exit(int(sys.argv[3]))
"""


def leaves(pid_file: Path, seconds: str, code: int) -> list[str]:
    return [sys.executable, "-c", LEAVES, str(pid_file), seconds, str(code)]


@pytest.fixture
def pid_file(tmp_path: Path) -> Iterator[Path]:
    """Where the check writes its leftover's pid; the leftover is killed however the test ends."""
    path = tmp_path / "leftover"
    yield path
    if path.exists():
        with contextlib.suppress(ProcessLookupError):
            os.kill(int(path.read_text()), signal.SIGKILL)


def running(pid: int) -> bool:
    return any(p.pid == pid for p in approvals.job_helper.list_processes())


@pytest.mark.parametrize("budget", [None, 7200], ids=["no-budget", "2h-budget"])
@pytest.mark.parametrize("code", [0, 1])
@pytest.mark.timeout(30)
def test_a_leftover_is_named_and_stopped_and_the_checks_exit_stands(
    monkeypatch, capsys, pid_file: Path, code: int, budget: float | None
) -> None:
    monkeypatch.setattr(approvals, "LEFTOVER_GRACE_SECONDS", 0.5, raising=False)
    began = time.monotonic()
    assert approvals.run_check(leaves(pid_file, "600", code), budget=budget) == (code, None)
    assert time.monotonic() - began < 15
    pid = int(pid_file.read_text())
    assert not running(pid)
    err = capsys.readouterr().err
    assert f"exited {code}" in err
    assert f"pid {pid} (sleep 600)" in err


def test_a_spent_budget_does_not_turn_an_exited_check_into_a_timeout(
    monkeypatch, pid_file: Path
) -> None:
    """The budget runs out during the grace: the command had already ended."""
    monkeypatch.setattr(approvals, "LEFTOVER_GRACE_SECONDS", 3.0, raising=False)
    assert approvals.run_check(leaves(pid_file, "600", 1), budget=2) == (1, None)
    assert not running(int(pid_file.read_text()))


def test_a_leftover_that_ends_within_the_grace_is_waited_for_and_not_named(
    monkeypatch, capsys, pid_file: Path
) -> None:
    monkeypatch.setattr(approvals, "LEFTOVER_GRACE_SECONDS", 20.0, raising=False)
    assert approvals.run_check(leaves(pid_file, "0.5", 0)) == (0, None)
    assert not running(int(pid_file.read_text()))
    assert capsys.readouterr().err == ""


def test_the_grace_is_short() -> None:
    assert 1 <= approvals.LEFTOVER_GRACE_SECONDS <= 10


def test_a_check_still_running_at_its_budget_is_still_a_timeout() -> None:
    assert approvals.run_check(["sleep", "60"], budget=0.3) == (
        approvals.TIMED_OUT,
        approvals.SPENT,
    )


def test_a_leftover_that_survives_sigkill_refuses(monkeypatch, capsys, pid_file: Path) -> None:
    """Nothing says such a check is over, so no exit code of it is reported."""
    helper = approvals.job_helper
    monkeypatch.setattr(approvals, "LEFTOVER_GRACE_SECONDS", 0.2, raising=False)
    stuck = [helper.ProcInfo(4242, 1, 4242, "D", "stuck")]
    monkeypatch.setattr(helper, "stop_job_processes", lambda *_, **__: stuck)
    with pytest.raises(approvals.Refused, match="may still run, after SIGKILL: pid 4242"):
        approvals.run_check(leaves(pid_file, "600", 0))
    assert "(sleep 600)" in capsys.readouterr().err
