"""A host child's heavy step takes its lead's LOOP_HEAVY_LOCK itself, so worker.md names no lock wrapper."""

from __future__ import annotations

import fcntl
import os
import threading
from pathlib import Path

import pytest
from approvals_harness import approvals


def test_a_heavy_step_waits_for_the_lead_s_lock_and_drops_it_from_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = tmp_path / "lead" / "heavy.lock"
    lock.parent.mkdir()
    monkeypatch.setenv("LOOP_HEAVY_LOCK", str(lock))
    monkeypatch.setattr(approvals, "take_slot", lambda say, land: (None, ""))
    ran = threading.Event()

    def step() -> None:
        with approvals.heavy_slot("test"):
            assert (
                "LOOP_HEAVY_LOCK" not in os.environ
            )  # a nested heavy step would wait on its own parent
            ran.set()

    with lock.open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        worker = threading.Thread(target=step)
        worker.start()
        assert not ran.wait(0.5)  # held by another worker of the same lead
    worker.join(5)
    assert ran.is_set()
    with lock.open("a") as again:  # released once the step ends
        fcntl.flock(again, fcntl.LOCK_EX | fcntl.LOCK_NB)
