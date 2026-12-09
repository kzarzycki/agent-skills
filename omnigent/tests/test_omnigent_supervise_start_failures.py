"""The supervisor's start-failure alarm (#3805): sessions on one host that keep failing to start raise one
``start-failure`` event to the chief of staff, naming the host, the sessions and the newest error line."""

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401
from test_omnigent_supervise_3697 import FullLeads

omnigent_agent = base.omnigent_agent

T0 = 1_700_000_000.0


def tmux(error_id: str) -> str:
    return (
        "Native Claude terminal failed to start (command too long); see the runner log for details: runner.log"
        f" Error ID: {error_id}.\nsecond line"
    )


def failed(
    sid: str, at: float, host: str = "h1", code: str = "native_terminal_start_failed"
) -> dict:
    """A session row as Omnigent's listing returns one whose terminal never started at ``at``: the error lives
    in the ``omnigent.last_task_error_*`` labels ``_persist_session_status_error_labels`` writes."""
    return {
        "id": sid,
        "title": f"lead {sid}",
        "status": "failed",
        "host_id": host,
        "parent_session_id": "lead1",  # a run of the registry's lead: another registry's is not this one's (#3945)
        "created_at": at,
        "updated_at": at,
        "labels": {
            "omnigent.last_task_error_code": code,
            "omnigent.last_task_error_message": tmux(f"err_{sid}"),
        },
    }


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    now = [T0]
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: now[0])
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    return now


def fleet() -> FullLeads:
    og = FullLeads(lead1=[base.told("brief", 60), base.ending("STILL WORKING: waiting on CI", 30)])
    og.hosts = lambda: {"h1": "studio", "h2": "laptop"}  # type: ignore[method-assign]
    return og


def alarms(og: FullLeads) -> list[str]:
    return [p for p in base.posted(og) if "start failures on" in p]


def sweep(og: FullLeads, registry: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """One supervisor run (a fresh start, so it also proves the dedupe survives a restart); the alarms it posted."""
    og.inbox.clear()
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    return alarms(og)


def test_two_start_failures_on_one_host_raise_one_alarm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: list[float]
) -> None:
    registry = base.follows(tmp_path, "lead1")
    og = fleet()
    og.sessions_rows = [
        failed("s2", T0 - 120, code="native_terminal_ensure_failed"),
        failed("s1", T0 - 600),
    ]

    [alarm] = sweep(og, registry, monkeypatch)
    assert "start failures on studio: 2 sessions failed to start in 8m (s1, s2)" in alarm
    assert "Error ID: err_s2." in alarm  # the newest failure's first line
    assert "err_s1" not in alarm and "second line" not in alarm

    assert sweep(og, registry, monkeypatch) == []


@pytest.mark.parametrize(
    "rows",
    [
        [("s1", 60, "h1", "native_terminal_start_failed")],  # one session is that session's problem
        [
            ("s1", 60, "h1", "native_terminal_start_failed"),
            ("s1", 30, "h1", "native_terminal_ensure_failed"),
        ],
        [
            ("s1", 60, "h1", "native_terminal_start_failed"),
            ("s2", 30, "h2", "native_terminal_start_failed"),
        ],
        [
            ("s1", 1500, "h1", "native_terminal_start_failed"),
            ("s2", 60, "h1", "native_terminal_start_failed"),
        ],
        [("s1", 60, "h1", "codex_turn_error"), ("s2", 30, "h1", "workspace_missing")],
    ],
    ids=["one-session", "one-session-twice", "two-hosts", "far-apart", "other-errors"],
)
def test_start_failures_below_threshold_raise_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    clock: list[float],
    rows: list[tuple[str, float, str, str]],
) -> None:
    registry = base.follows(tmp_path, "lead1")
    og = fleet()
    og.sessions_rows = [failed(sid, T0 - ago, host, code) for sid, ago, host, code in rows]

    assert sweep(og, registry, monkeypatch) == []


def test_a_long_outage_alarms_once_until_a_quiet_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: list[float]
) -> None:
    """A chain of failures, each within the window of the last, is one outage however long it runs: the
    covered time moves on with it. Only a burst after a quiet window alarms again."""
    registry = base.follows(tmp_path, "lead1")
    og = fleet()
    og.sessions_rows = [failed("s1", T0), failed("s2", T0 + 60)]
    clock[0] = T0 + 120
    assert len(sweep(og, registry, monkeypatch)) == 1

    # every 700 s one more session fails: from the third, the window holds none of the first alarm's failures,
    # so only a covered time that moved on keeps it quiet
    for step, sid in enumerate(["s3", "s4", "s5", "s6"], start=1):
        og.sessions_rows.append(failed(sid, T0 + 60 + 700 * step))
        clock[0] = T0 + 120 + 700 * step
        assert sweep(og, registry, monkeypatch) == [], sid

    # the outage ends; after a quiet window a new burst alarms
    quiet = T0 + 60 + 700 * 4 + 2000
    og.sessions_rows = [failed("s7", quiet), failed("s8", quiet + 30)]
    clock[0] = quiet + 60
    [alarm] = sweep(og, registry, monkeypatch)
    assert "(s7, s8)" in alarm


def test_a_large_burst_says_how_many_ids_it_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: list[float]
) -> None:
    registry = base.follows(tmp_path, "lead1")
    og = fleet()
    og.sessions_rows = [failed(f"s{i}", T0 - 600 + 60 * i) for i in range(1, 8)]

    [alarm] = sweep(og, registry, monkeypatch)
    assert "7 sessions failed to start" in alarm
    assert "(s2, s3, s4, s5, s6, s7 and 1 more)" in alarm


def test_start_failure_routes_to_chief_of_staff() -> None:
    def no_ask() -> tuple[str, str]:
        raise AssertionError("a start failure is settled by rule, never by the model")

    assert omnigent_agent.route({"kind": "start-failure", "line": ""}, no_ask)[:2] == (
        "rule",
        "act",
    )
