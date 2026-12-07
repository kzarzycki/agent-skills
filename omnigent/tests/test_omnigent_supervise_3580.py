"""#3580: `direct-idle` means a direct thread looks abandoned (a default of hours), not that the owner paused."""

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401
from test_omnigent_queue_rejects import acts, fleet, omnigent_agent, run
from test_omnigent_supervise_3195 import RepoGitHub, _issue

HOUR = 3600


def _idle_wakes(og: base.Leads) -> list[str]:
    return [p for p in base.posted(og) if "direct session idle" in p]


def _direct(tmp_path: Path, turns: list) -> tuple[Path, base.Leads]:
    registry = base.follows(tmp_path, "d1")
    assert omnigent_agent.mark_direct(registry, "d1")
    return registry, base.Leads(d1=turns)


def test_default_threshold_is_hours() -> None:
    assert omnigent_agent.DIRECT_IDLE_MINUTES == 240.0
    assert omnigent_agent.DIRECT_IDLE_SECONDS == 240.0 * 60


def test_owner_back_and_forth_under_default_threshold_sends_zero_alerts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Gaps of 25-90 minutes between exchanges: the old 10-minute default would wake each time.
    registry, og = _direct(
        tmp_path,
        [
            base.told("let's work through the spec", 3 * HOUR),
            base.ending("Draft one", int(2.5 * HOUR)),
            base.told("tighten section 2", int(1.5 * HOUR)),
            base.ending("Tightened", int(1.4 * HOUR)),
            base.told("ok, now the tests", 40 * 60),
            base.ending("Tests outlined", 35 * 60),
        ],
    )
    base.supervised(
        og,
        registry,
        monkeypatch,
        4,
        notify="cos",
        console=True,
        direct_idle_after=omnigent_agent.DIRECT_IDLE_SECONDS,
    )
    assert base.posted(og) == []


def test_owner_message_after_agent_turn_keeps_thread_quiet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The agent's last turn ended long ago, but the owner wrote since: not abandoned.
    registry, og = _direct(
        tmp_path,
        [base.ending("Spec ready", 6 * HOUR), base.told("one more thought", 30 * 60)],
    )
    base.supervised(
        og, registry, monkeypatch, 3, notify="cos", console=True, direct_idle_after=4 * HOUR
    )
    assert base.posted(og) == []


def test_no_owner_turn_past_default_threshold_sends_exactly_one_alert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry, og = _direct(
        tmp_path,
        [base.told("design it", 6 * HOUR), base.ending("Spec ready", int(5.5 * HOUR))],
    )
    base.supervised(
        og,
        registry,
        monkeypatch,
        4,
        notify="cos",
        console=True,
        direct_idle_after=omnigent_agent.DIRECT_IDLE_SECONDS,
    )
    wakes = _idle_wakes(og)
    assert len(wakes) == 1
    assert "d1" in wakes[0]
    assert "push forward" in wakes[0]
    assert "5h30m" in wakes[0]
    assert "10m" not in wakes[0]


def test_just_under_threshold_is_silent_just_over_wakes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry, og = _direct(tmp_path, [base.told("x", 4 * HOUR), base.ending("y", 4 * HOUR - 120)])
    base.supervised(
        og,
        registry,
        monkeypatch,
        2,
        notify="cos",
        console=True,
        direct_idle_after=omnigent_agent.DIRECT_IDLE_SECONDS,
    )
    assert _idle_wakes(og) == []
    og.histories["d1"][-2]["created_at"] -= 300
    og.histories["d1"][-1]["created_at"] -= 300
    base.supervised(
        og,
        registry,
        monkeypatch,
        2,
        notify="cos",
        console=True,
        direct_idle_after=omnigent_agent.DIRECT_IDLE_SECONDS,
    )
    assert len(_idle_wakes(og)) == 1


def test_approved_spec_alerts_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    registry, og = fleet(tmp_path)
    gh = RepoGitHub(monkeypatch)
    gh.issues = [_issue(3580, "Spec", labels=("approved:spec",))]
    run(og, registry, monkeypatch, 3)
    told = acts(og, "approved:spec")
    assert len(told) == 1
    assert "#3580" in told[0]
    event = {"kind": "approved-spec", "session": "", "last": "", "line": "x"}
    assert omnigent_agent.route(event, lambda: pytest.fail("no model")) == (
        "rule",
        "act",
        "an approved spec has no open PR or active lead: dispatch its build",
    )
