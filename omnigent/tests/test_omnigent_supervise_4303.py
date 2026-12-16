"""#4303: `direct-idle` stays quiet while the session's last turn ends on a wait that holds."""

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401
from test_omnigent_queue_rejects import omnigent_agent

HOUR = 3600
PEER = "ab" * 16


def _utc(hours: float) -> str:
    when = datetime.now(UTC) + timedelta(hours=hours)
    return when.strftime("%Y-%m-%dT%H:%M")


def _idle_wakes(
    ending: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    word: str = "direct session idle",
    **peer,
) -> list[str]:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "d1")
    assert omnigent_agent.mark_direct(registry, "d1")
    og = base.Leads(
        d1=[base.told("go", 6 * HOUR), base.ending(ending, int(5.5 * HOUR))],
        **{PEER: [base.told("x", HOUR)]},
    )
    og.snaps[PEER] = peer
    base.supervised(
        og,
        registry,
        monkeypatch,
        3,
        notify="cos",
        console=True,
        direct_idle_after=omnigent_agent.DIRECT_IDLE_SECONDS,
    )
    return [t for _, t in og.inbox if word in t]


def test_no_wait_still_alerts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert len(_idle_wakes("Spec ready", tmp_path, monkeypatch)) == 1


def test_parked_is_quiet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _idle_wakes("PARKED: waiting on capacity", tmp_path, monkeypatch) == []


def test_future_until_is_quiet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    text = f"STILL WORKING: later\nWaits: until {_utc(2)}"
    assert _idle_wakes(text, tmp_path, monkeypatch) == []


def test_expired_until_still_alerts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # a time that passed holds nothing off: the session is told (its deadline wake, which names the
    # same stalled session, is the one told within a poll, as before)
    text = f"STILL WORKING: later\nWaits: until {_utc(-2)}"
    assert len(_idle_wakes(text, tmp_path, monkeypatch, word="has passed")) == 1


def test_live_waited_session_is_quiet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    text = f"STILL WORKING: child\nWaits: {PEER}"
    assert _idle_wakes(text, tmp_path, monkeypatch, status="running") == []


def test_finished_waited_session_still_alerts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = f"STILL WORKING: child\nWaits: {PEER}"
    old = {"status": "idle", "updated_at": time.time() - 10 * HOUR}
    assert len(_idle_wakes(text, tmp_path, monkeypatch, **old)) == 1


def test_archived_waited_session_still_alerts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = f"STILL WORKING: child\nWaits: {PEER}"
    assert len(_idle_wakes(text, tmp_path, monkeypatch, archived=True, status="running")) == 1


def test_failed_session_with_a_parked_ending_still_alerts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "d1")
    assert omnigent_agent.mark_direct(registry, "d1")
    og = base.Leads(
        d1=[base.told("go", 6 * HOUR), base.ending("PARKED: waiting on capacity", int(5.5 * HOUR))]
    )
    og.snaps["d1"] = {"status": "failed"}
    base.supervised(
        og,
        registry,
        monkeypatch,
        3,
        notify="cos",
        console=True,
        direct_idle_after=omnigent_agent.DIRECT_IDLE_SECONDS,
    )
    assert [t for _, t in og.inbox if "direct session failed" in t]
