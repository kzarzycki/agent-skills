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
    wakes_after_next_tick: list[int] = []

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
        elif poll == 2:
            # Must have woken on poll 2 itself, before PR_POLL_SECONDS elapsed.
            wakes_after_next_tick.append(len(_wakes(og)))
            offset[0] += omnigent_agent.PR_POLL_SECONDS + 5.0
        else:
            # Subsequent ticks well past PR_POLL_SECONDS must not double-wake.
            offset[0] += omnigent_agent.PR_POLL_SECONDS + 5.0

    supervised(og, registry, monkeypatch, 4, between, notify=COS, console=True, fyi="post")
    assert wakes_after_next_tick == [1]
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


def test_done_session_transitioning_to_stopped_does_not_wake_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snap = {"status": "idle", "updated_at": time.time() - 30}
    registry, og = manager(
        tmp_path,
        f"STILL WORKING: waiting on {WORKER}. Report: m.md",
        m={"status": "idle"},
        **{WORKER: snap},
    )
    og.histories[WORKER] = [ending("DONE: shipped. Report: w.md", 30)]
    monkeypatch.setattr(og, "kin", lambda sid: {})
    offset = skewed(monkeypatch)

    def between(poll: int) -> None:
        offset[0] += omnigent_agent.PR_POLL_SECONDS + 5.0
        if poll == 1:
            og.snaps[WORKER]["status"] = "stopped"

    supervised(og, registry, monkeypatch, 3, between, notify=COS, console=True, fyi="post")
    wakes = _wakes(og)
    assert len(wakes) == 1
    assert "ended DONE at" in wakes[0]


def test_failed_wait_target_wakes_once_with_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snap = {"status": "failed", "updated_at": time.time() - 30}
    registry, og = manager(
        tmp_path,
        f"STILL WORKING: waiting on {WORKER}. Report: m.md",
        m={"status": "idle"},
        **{WORKER: snap},
    )
    og.histories[WORKER] = [ending("Provider 503 while running tests", 30)]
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
    assert f"{WORKER} failed: Provider 503 while running tests" in wakes[0]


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
    assert f"{WORKER} archived" in wakes[0] and "your wait names it" in wakes[0]


@pytest.mark.parametrize(
    ("snap", "history"),
    [
        (
            {"status": "idle", "archived": True, "updated_at": 1700000000.0},
            [ending("DONE: shipped. Report: w.md", 30)],
        ),
        (
            {"status": "failed", "updated_at": 1700000000.0},
            [ending("boom", 30)],
        ),
        (
            {"status": "stopped", "updated_at": 1700000000.0},
            [ending("STILL WORKING: compiling", 30)],
        ),
        (
            {"status": "stopped", "updated_at": 1700000000.0},
            [ending("DONE: shipped. Report: w.md", 30)],
        ),
    ],
)
def test_transient_history_read_failure_on_terminal_target_does_not_wake_twice(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    snap: dict,
    history: list[dict],
) -> None:
    """If og.items(other) fails on poll 1 and succeeds on poll 2 for the same terminal
    snapshot, the supervisor must wake the lead once, not twice."""
    registry, og = manager(
        tmp_path,
        f"STILL WORKING: waiting on {WORKER}. Report: m.md",
        m={"status": "idle"},
        **{WORKER: dict(snap)},
    )
    og.histories[WORKER] = history
    monkeypatch.setattr(og, "kin", lambda sid: {})
    real_items = og.items
    calls = [0]

    def flaky_items(sid: str) -> list[dict]:
        if sid == WORKER:
            calls[0] += 1
            if calls[0] == 1:
                raise omnigent_agent.Fail("HTTP 500: transient")
        return real_items(sid)

    monkeypatch.setattr(og, "items", flaky_items)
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
    assert calls[0] >= 2
    assert len(_wakes(og)) == 1


def test_prose_wait_naming_multiple_sessions_wakes_on_second_archived_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When prose STILL WORKING names a running session first and an archived session second,
    wait_of picks the first id, so wait_news must still inspect extra named ids and wake once."""
    registry, og = manager(
        tmp_path,
        f"STILL WORKING: waiting on worker {OTHER} and verifier {WORKER}. Report: m.md",
        m={"status": "idle"},
        **{
            OTHER: {"status": "running", "updated_at": time.time()},
            WORKER: {"status": "idle", "archived": True, "updated_at": time.time() - 30},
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


@pytest.mark.parametrize(
    "prose",
    [
        f"STILL WORKING: waiting on {WORKER}, will report to {OTHER}. Report: m.md",
        f"STILL WORKING: waiting on {WORKER} (parent {OTHER}). Report: m.md",
        f"STILL WORKING: waiting on {WORKER}, commit deadbeefdeadbeefdeadbeefdeadbeef. Report: m.md",
    ],
)
def test_prose_wait_with_extra_running_or_unknown_hex_still_wakes_on_worker_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prose: str
) -> None:
    """Extra 32-hex ids mentioned in prose must not hold pending and swallow the waited
    worker's DONE wake."""
    registry, og = manager(
        tmp_path,
        prose,
        m={"status": "idle"},
        **{
            WORKER: {"status": "idle", "updated_at": time.time() - 30},
            OTHER: {"status": "running", "updated_at": time.time()},
        },
    )
    og.histories[WORKER] = [ending("DONE: shipped. Report: w.md", 30)]
    monkeypatch.setattr(og, "kin", lambda sid: {OTHER: time.time()})
    real_info = og.info

    def info_or_404(sid: str) -> dict:
        if sid == "deadbeefdeadbeefdeadbeefdeadbeef":
            raise omnigent_agent.Fail("HTTP 404: not a session")
        return real_info(sid)

    monkeypatch.setattr(og, "info", info_or_404)
    offset = skewed(monkeypatch)
    supervised(
        og,
        registry,
        monkeypatch,
        2,
        lambda _: offset.__setitem__(0, offset[0] + omnigent_agent.PR_POLL_SECONDS + 5.0),
        notify=COS,
        console=True,
        fyi="post",
    )
    wakes = _wakes(og)
    assert len(wakes) == 1
    assert WORKER in wakes[0] and "DONE" in wakes[0]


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


@pytest.mark.parametrize(
    ("bystander_snap", "bystander_history"),
    [
        ({"status": "idle", "archived": True, "updated_at": 1700000000.0}, []),
        ({"status": "failed", "updated_at": 1700000000.0}, [ending("boom", 30)]),
        ({"status": "idle", "updated_at": 1700000000.0}, [ending("USER NEEDED: pick", 30)]),
        ({"status": "idle", "updated_at": 1700000000.0}, [ending("PARKED: quota", 30)]),
    ],
)
def test_ended_bystander_in_prose_neither_wakes_nor_hides_worker_done(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    bystander_snap: dict,
    bystander_history: list[dict],
) -> None:
    """When prose names a waited worker and a bystander session (e.g. '(it replaces <old>)'),
    the ended bystander must not wake the lead while the worker runs, nor replace the worker's
    DONE wake once the worker finishes."""
    registry, og = manager(
        tmp_path,
        f"STILL WORKING: waiting on {WORKER} (it replaces {OTHER}). Report: m.md",
        m={"status": "idle"},
        **{
            WORKER: {"status": "running", "updated_at": time.time()},
            OTHER: dict(bystander_snap),
        },
    )
    og.histories[OTHER] = bystander_history
    monkeypatch.setattr(og, "kin", lambda sid: {})
    offset = skewed(monkeypatch)
    wakes_while_running: list[int] = []

    def between(poll: int) -> None:
        if poll == 1:
            wakes_while_running.append(len(_wakes(og)))
            og.snaps[WORKER] = {"status": "idle", "updated_at": time.time()}
            og.histories[WORKER] = [ending("DONE: shipped. Report: w.md", 0)]
        offset[0] += omnigent_agent.PR_POLL_SECONDS + 5.0

    supervised(og, registry, monkeypatch, 3, between, notify=COS, console=True, fyi="post")
    assert wakes_while_running == [0]
    wakes = _wakes(og)
    assert len(wakes) == 1
    assert WORKER in wakes[0] and "DONE: shipped." in wakes[0]


def test_second_unreadable_archived_end_wakes_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If an archived target with unreadable history is revived and archived again with a new
    updated_at while history still fails to read, the second end must wake the lead again."""
    registry, og = manager(
        tmp_path,
        f"STILL WORKING: waiting on {WORKER}. Report: m.md",
        m={"status": "idle"},
        **{WORKER: {"status": "idle", "archived": True, "updated_at": time.time() - 600}},
    )
    monkeypatch.setattr(og, "kin", lambda sid: {})
    real_items = og.items

    def failing_items(sid: str) -> list[dict]:
        if sid == WORKER:
            raise omnigent_agent.Fail("HTTP 500: unreadable")
        return real_items(sid)

    monkeypatch.setattr(og, "items", failing_items)
    offset = skewed(monkeypatch)

    def between(poll: int) -> None:
        offset[0] += omnigent_agent.PR_POLL_SECONDS + 5.0
        if poll == 2:
            og.snaps[WORKER]["updated_at"] = time.time() - 100

    supervised(og, registry, monkeypatch, 4, between, notify=COS, console=True, fyi="post")
    assert len(_wakes(og)) == 2
