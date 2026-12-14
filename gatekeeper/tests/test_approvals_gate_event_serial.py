"""approvals.py: `gate` events are written one at a time, so a step's first beat and its repeating beat never read the
same seq and write it twice (seen as `[1, 2, 3, 4, 4, ...]` in test_gate_waiting_beats on a loaded host, #4239)."""

from __future__ import annotations

import threading
from typing import Any

import pytest
from approvals_harness import approvals


def test_two_gate_events_at_once_are_written_one_after_the_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inside, most = [0], [0]
    second_in = threading.Event()

    def emit(kind: str, branch: str, state: str, **_: Any) -> str:
        inside[0] += 1
        most[0] = max(most[0], inside[0])
        if inside[0] > 1:
            second_in.set()
        else:
            # the first writer holds on until a second one gets in beside it, or for 1 s when none can
            second_in.wait(1)
        inside[0] -= 1
        return "c" * 40

    monkeypatch.setattr(approvals.loop_events, "emit", emit)
    writers = [
        threading.Thread(target=approvals.gate_event, args=("claude/x", "waiting"))
        for _ in range(2)
    ]
    for writer in writers:
        writer.start()
    for writer in writers:
        writer.join(10)
    assert most[0] == 1
