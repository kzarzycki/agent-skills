"""The supervisor's start-failure alarm (#3805): sessions on one host that keep failing to start raise one
``start-failure`` event to the chief of staff, naming the host, the sessions and the newest error line."""

import json
import time
from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401
from test_omnigent_supervise_3697 import FullLeads

omnigent_agent = base.omnigent_agent

TMUX = (
    "Native Claude terminal failed to start (command too long); see the runner log for details: runner.log"
    " Error ID: err_1."
)


def failed(
    sid: str, ago: float, host: str = "h1", code: str = "native_terminal_start_failed"
) -> dict:
    """A session row as Omnigent's listing returns one whose terminal never started: the error lives in
    the ``omnigent.last_task_error_*`` labels ``_persist_session_status_error_labels`` writes."""
    at = time.time() - ago
    return {
        "id": sid,
        "title": f"lead {sid}",
        "status": "failed",
        "host_id": host,
        "created_at": at,
        "updated_at": at,
        "labels": {
            "omnigent.last_task_error_code": code,
            "omnigent.last_task_error_message": f"{TMUX}\nsecond line",
        },
    }


def fleet() -> FullLeads:
    og = FullLeads(lead1=[base.told("brief", 60), base.ending("STILL WORKING: waiting on CI", 30)])
    og.hosts = lambda: {"h1": "studio", "h2": "laptop"}  # type: ignore[method-assign]
    return og


def alarms(og: FullLeads) -> list[str]:
    return [p for p in base.posted(og) if "start failures on" in p]


@pytest.fixture(autouse=True)
def post_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)


def test_two_start_failures_on_one_host_raise_one_alarm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = base.follows(tmp_path, "lead1")
    og = fleet()
    og.sessions_rows = [
        failed("s1", 600),
        failed("s2", 120, code="native_terminal_ensure_failed"),
    ]

    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)

    [alarm] = alarms(og)
    assert "start failures on studio: 2 sessions failed to start" in alarm
    assert "s1" in alarm and "s2" in alarm
    assert "command too long" in alarm and "second line" not in alarm

    og.inbox.clear()
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert alarms(og) == []


@pytest.mark.parametrize(
    "rows",
    [
        [failed("s1", 60)],  # one session is that session's problem
        [failed("s1", 60, host="h1"), failed("s2", 30, host="h2")],  # one per host
        [failed("s1", 1500), failed("s2", 60)],  # the first is outside the window
        [failed("s1", 60, code="codex_turn_error"), failed("s2", 30, code="workspace_missing")],
    ],
    ids=["one-session", "two-hosts", "far-apart", "other-errors"],
)
def test_start_failures_below_threshold_raise_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rows: list[dict]
) -> None:
    registry = base.follows(tmp_path, "lead1")
    og = fleet()
    og.sessions_rows = rows

    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)

    assert alarms(og) == []


def test_start_failure_outage_alarms_once_until_quiet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = base.follows(tmp_path, "lead1")
    og = fleet()
    og.sessions_rows = [failed("s1", 800), failed("s2", 700)]
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert len(alarms(og)) == 1

    # the same outage goes on: a third session fails, and nothing more is posted
    og.inbox.clear()
    og.sessions_rows.append(failed("s3", 5))
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert alarms(og) == []

    # the outage ended a while ago (its newest covered failure is past a quiet window): a new burst alarms
    state_path = registry.with_suffix(".state.json")
    state = json.loads(state_path.read_text())
    state["start_failures"]["h1"] = time.time() - 2000
    state_path.write_text(json.dumps(state))
    og.inbox.clear()
    og.sessions_rows = [failed("s4", 60), failed("s5", 30)]
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    [alarm] = alarms(og)
    assert "s4" in alarm and "s5" in alarm


def test_start_failure_routes_to_chief_of_staff() -> None:
    def no_ask() -> tuple[str, str]:
        raise AssertionError("a start failure is settled by rule, never by the model")

    assert omnigent_agent.route({"kind": "start-failure", "line": ""}, no_ask)[:2] == (
        "rule",
        "act",
    )
