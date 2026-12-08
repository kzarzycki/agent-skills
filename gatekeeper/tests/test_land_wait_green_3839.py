"""`land --wait` runs its round as soon as CI turns green, and says when a repeated line was read (#3839).

A wait whose PR went green used to reprint the round before's "no `check` on the head commit yet" for 5 to 9 minutes:
the probe saw the move but waited out the nap, and a green that landed between the round's read and the next probe's
first read was no move at all, so the round waited the full FULL.
"""

from __future__ import annotations

import re
from typing import Any

import pytest
import test_land_wait_budget as budget
from approvals_harness import approvals

wait = budget.wait  # the land --wait fixture, under its own name

GREEN = [{"name": "check", "status": "completed", "conclusion": "success"}]


def test_ci_that_turns_green_while_the_round_runs_runs_the_next_round_on_the_first_poll(
    wait: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    wait["held"] = False
    landing = approvals.landing

    def green_during_the_second(pr: Any, only: bool = False) -> tuple[int, bool]:
        result = landing(pr, only)
        if len(wait["rounds"]) == 2:  # after this round's read, before the next probe's
            wait["hub"].runs = GREEN
        return result

    monkeypatch.setattr(approvals, "landing", green_during_the_second)
    approvals.land(7, wait=True)
    full = float(approvals.FULL)
    assert wait["rounds"][:3] == [0.0, full, full + approvals.POLL]


def test_a_round_that_still_waits_after_green_is_tried_once_more_then_backs_off(
    wait: dict[str, Any],
) -> None:
    """The round after a green can read GitHub's rollup before it caught up: it runs once more on the next probe's first
    poll, and a PR still waiting then (green but blocked on something else) waits for a move or FULL, never every POLL."""
    wait["held"] = False
    wait["ticks"].append((120, lambda: setattr(wait["hub"], "runs", GREEN)))
    approvals.land(7, wait=True)
    once_more = 120.0 + approvals.POLL
    assert wait["rounds"][:4] == [0.0, 120.0, once_more, once_more + approvals.FULL]


def test_a_line_said_again_between_rounds_names_when_it_was_read(
    wait: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    wait["held"] = False
    landing = approvals.landing

    def saying(pr: Any, only: bool = False) -> tuple[int, bool]:
        print("#7: no `check` on the head commit yet")
        return landing(pr, only)

    monkeypatch.setattr(approvals, "landing", saying)
    approvals.land(7, wait=True)
    out = capsys.readouterr().out
    assert re.search(
        r"^\[as read at \d\d:\d\d:\d\dZ\] #7: no `check` on the head commit yet$", out, re.MULTILINE
    )
    assert re.search(
        r"^#7: no `check` on the head commit yet$", out, re.MULTILINE
    )  # a fresh read says it plain
