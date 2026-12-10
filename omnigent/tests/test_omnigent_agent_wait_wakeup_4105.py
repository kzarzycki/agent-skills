"""Regression tests for supervisor wakeup on settled/archived wait targets (#4105)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from test_omnigent_agent import (
    COS,
    OTHER,
    WORKER,
    ending,
    manager,
    omnigent_agent,
    said,
    skewed,
    supervised,
)


def _wakes(og, sid: str = "m") -> list[str]:
    return [t for s, t in og.inbox if s == sid and "your wait names it" in t]


def test_lead_entering_wait_on_already_idle_archived_worker_wakes_next_tick_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lead entering a new turn waiting on an already idle+archived session (absent from kin)
    wakes on the very next tick — even inside PR_POLL_SECONDS of its previous wait — with the
    worker's summary, and does not double-wake on later ticks."""
    archived_worker = {"status": "idle", "archived": True, "updated_at": time.time() - 60}
    registry, og = manager(
        tmp_path,
        "STILL WORKING: preparing next step. Report: m.md",
        m={"status": "idle"},
        **{WORKER: archived_worker},
    )
    og.histories[WORKER] = [ending("DONE: branch pushed and CI green. Report: w.md", 60)]
    # Archived workers are not returned by child_sessions / kin.
    monkeypatch.setattr(og, "kin", lambda sid: {})
    offset = skewed(monkeypatch)

    def between(poll: int) -> None:
        if poll == 1:
            # 10s later (< PR_POLL_SECONDS), the lead finishes a new turn waiting on WORKER.
            offset[0] += 10.0
            og.histories["m"].append(
                {
                    **ending(f"STILL WORKING: waiting on {WORKER}. Report: m.md", 0),
                    "id": "m-turn-2",
                }
            )
        else:
            # Subsequent ticks well past PR_POLL_SECONDS must not double-wake.
            offset[0] += omnigent_agent.PR_POLL_SECONDS + 5.0

    supervised(og, registry, monkeypatch, 4, between, notify=COS, console=True, fyi="post")
    wakes = _wakes(og)
    assert len(wakes) == 1
    assert WORKER in wakes[0]
    assert "archived (ended DONE at" in wakes[0]
    assert "DONE: branch pushed and CI green." in wakes[0]


@pytest.mark.parametrize(
    ("status", "history"),
    [
        ("stopped", [ending("STILL WORKING: compiling", 100)]),
        ("stopped", [ending("Pass 1 written.", 100), said("user", "continue", "u1")]),
        ("stopped", []),
        ("cancelled", [ending("STILL WORKING: running", 100)]),
    ],
)
def test_lead_waiting_on_stopped_or_cancelled_session_wakes_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    history: list[dict],
) -> None:
    snap = {"status": status, "updated_at": time.time() - 30}
    registry, og = manager(
        tmp_path,
        f"STILL WORKING: waiting on {WORKER}. Report: m.md",
        m={"status": "idle"},
        **{WORKER: snap},
    )
    og.histories[WORKER] = history
    monkeypatch.setattr(og, "kin", lambda sid: {})
    offset = skewed(monkeypatch)
    supervised(
        og,
        registry,
        monkeypatch,
        3,
        lambda _: offset.__setitem__(0, offset[0] + omnigent_agent.PR_POLL_SECONDS + 5.0),
        notify=COS,
        console=True,
        fyi="post",
    )
    wakes = _wakes(og)
    assert len(wakes) == 1
    assert f"{WORKER} {status}" in wakes[0]


def test_archived_wait_target_wakes_even_when_history_read_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snap = {"status": "idle", "archived": True, "updated_at": time.time() - 30}
    registry, og = manager(
        tmp_path,
        f"STILL WORKING: waiting on {WORKER}. Report: m.md",
        m={"status": "idle"},
        **{WORKER: snap},
    )
    monkeypatch.setattr(og, "kin", lambda sid: {})
    real_items = og.items

    def failing_items(sid: str) -> list[dict]:
        if sid == WORKER:
            raise omnigent_agent.Fail("HTTP 404: archived history gone")
        return real_items(sid)

    monkeypatch.setattr(og, "items", failing_items)
    offset = skewed(monkeypatch)
    supervised(
        og,
        registry,
        monkeypatch,
        3,
        lambda _: offset.__setitem__(0, offset[0] + omnigent_agent.PR_POLL_SECONDS + 5.0),
        notify=COS,
        console=True,
        fyi="post",
    )
    wakes = _wakes(og)
    assert len(wakes) == 1
    assert f"{WORKER} archived; your wait names it" in wakes[0]


def test_prose_wait_naming_multiple_sessions_wakes_on_archived_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When prose STILL WORKING names two session IDs, wait_of does not hold both,
    so wait_news must still inspect lead['named'] and wake once when one is archived."""
    registry, og = manager(
        tmp_path,
        f"STILL WORKING: waiting on worker {WORKER} and verifier {OTHER}. Report: m.md",
        m={"status": "idle"},
        **{
            WORKER: {"status": "idle", "archived": True, "updated_at": time.time() - 30},
            OTHER: {"status": "running", "updated_at": time.time()},
        },
    )
    og.histories[WORKER] = [ending("DONE: fixed. Report: w.md", 30)]
    monkeypatch.setattr(og, "kin", lambda sid: {OTHER: time.time()})
    offset = skewed(monkeypatch)
    supervised(
        og,
        registry,
        monkeypatch,
        3,
        lambda _: offset.__setitem__(0, offset[0] + omnigent_agent.PR_POLL_SECONDS + 5.0),
        notify=COS,
        console=True,
        fyi="post",
    )
    wakes = _wakes(og)
    assert len(wakes) == 1
    assert WORKER in wakes[0] and "archived" in wakes[0]


def test_explicit_waits_trailer_does_not_wake_on_prose_archived_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An explicit Waits: trailer is authoritative; mentioning an old archived session in prose
    must not trigger a spurious wake while the trailer target is still pending."""
    registry, og = manager(
        tmp_path,
        f"STILL WORKING: {WORKER} finished, now waiting on PR.\nWaits: #976",
        m={"status": "idle"},
        **{WORKER: {"status": "idle", "archived": True, "updated_at": time.time() - 30}},
    )
    monkeypatch.setattr(og, "kin", lambda sid: {})
    monkeypatch.setattr(omnigent_agent, "pr_settled", lambda pr, repo="": None)
    supervised(og, registry, monkeypatch, 2, notify=COS, console=True, fyi="post")
    assert _wakes(og) == []
