"""#3719: every session the supervisor leaves to the owner (``direct``, or an unspent ``owner_turn``) goes to its
manager as an ``act`` event after the idle timeout, once per idle stretch, with the push-forward text."""

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401  (the fixtures apply here by name)

omnigent_agent = base.omnigent_agent
typed = base.typed
HOUR = 3600
LAST = "STILL WORKING: spec drafted, next is the owner's read.\nWaits: supervisor"


def idle_events(og: base.Leads) -> list[str]:
    return [p for p in base.posted(og) if "session idle" in p]


def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, og: base.Leads, direct: bool) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "d1")
    if direct:
        assert omnigent_agent.mark_direct(registry, "d1")
    base.supervised(
        og, registry, monkeypatch, 3, notify="cos", console=True, direct_idle_after=4 * HOUR
    )


def test_a_direct_session_idle_past_the_timeout_is_pushed_forward_not_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Leads(d1=[base.told("design it", 6 * HOUR), base.ending(LAST, 5 * HOUR)])
    run(tmp_path, monkeypatch, og, direct=True)
    [event] = idle_events(og)
    assert "d1" in event and "5h00m" in event
    assert "Waits: supervisor" in event  # the last turn's ending, quoted
    assert "push it forward" in event.lower()
    assert "only when the next step is theirs" in event
    assert "abandoned" not in event


def test_an_owner_driven_lead_with_an_unanswered_owner_message_gets_the_same_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the owner wrote last and nothing answered: the supervisor leaves it to them, so the timeout covers it
    og = base.Leads(
        d1=[
            base.told("brief", 7 * HOUR),
            base.ending(LAST, 6 * HOUR),
            {**typed("what about the second case?", 1), "created_at": base.time.time() - 5 * HOUR},
        ]
    )
    run(tmp_path, monkeypatch, og, direct=False)
    [event] = idle_events(og)
    assert "owner-driven session idle" in event and "Waits: supervisor" in event


def test_under_the_timeout_nothing_is_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Leads(d1=[base.told("design it", 2 * HOUR), base.ending(LAST, HOUR)])
    run(tmp_path, monkeypatch, og, direct=True)
    assert idle_events(og) == []


def test_a_quiet_session_is_raised_once_per_stretch_and_again_after_a_new_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Leads(d1=[base.told("design it", 9 * HOUR), base.ending(LAST, 8 * HOUR)])
    registry = base.follows(tmp_path, "d1")
    assert omnigent_agent.mark_direct(registry, "d1")
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    for _ in range(2):  # a restart on the same stretch raises nothing more
        base.supervised(
            og, registry, monkeypatch, 3, notify="cos", console=True, direct_idle_after=4 * HOUR
        )
    assert len(idle_events(og)) == 1
    og.histories["d1"] += [base.told("one more", 6 * HOUR), base.ending("Done again", 5 * HOUR)]
    base.supervised(
        og, registry, monkeypatch, 3, notify="cos", console=True, direct_idle_after=4 * HOUR
    )
    assert len(idle_events(og)) == 2


def test_the_event_routes_act_to_the_manager() -> None:
    event = {"kind": "direct-idle", "owner_turn": True, "session": "a", "last": "", "line": "x"}
    assert omnigent_agent.route(event, lambda: pytest.fail("no model"))[:2] == ("rule", "act")


PROMPT = {"elicitation_id": "e1", "params": {"message": "Claude wants to call **Bash**"}}


@pytest.mark.parametrize("direct", [True, False], ids=["direct", "owner turn"])
@pytest.mark.parametrize(
    ("snap", "state"),
    [
        ({"status": "failed", "last_task_error": {"message": "HTTP 502"}}, "failed"),
        ({"status": "idle", "pending_elicitations": [PROMPT]}, "blocked"),
    ],
    ids=["failed", "blocked"],
)
def test_a_failed_or_blocked_session_the_owner_left_reaches_its_manager(
    snap: dict, state: str, direct: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    turns = [base.told("brief", 8 * HOUR), base.ending("working on it", 7 * HOUR)]
    if not direct:
        turns.append({**typed("go on", 1), "created_at": base.time.time() - 6 * HOUR})
    og = base.Leads(d1=turns)
    og.snaps["d1"] = snap
    run(tmp_path, monkeypatch, og, direct=direct)
    [event] = [p for p in base.posted(og) if f"session {state}" in p]
    assert "working on it" in event and "push forward" in event.lower()


def test_an_answered_owner_turn_whose_end_was_only_recorded_reaches_its_manager(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the lead ends USER NEEDED with no card; the owner's turn records it, then spends the owner's message
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "d1")
    og = base.Leads(
        d1=[
            base.told("brief", 8 * HOUR),
            {**typed("design it", 1), "created_at": base.time.time() - 7 * HOUR},
            base.ending("USER NEEDED: choose A or B", 6 * HOUR),
        ]
    )
    base.supervised(
        og, registry, monkeypatch, 4, notify="cos", console=True, direct_idle_after=4 * HOUR
    )
    [event] = idle_events(og)
    assert "choose A or B" in event and "owner-driven session idle" in event


def test_a_later_turn_ends_the_recorded_turns_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Leads(
        d1=[
            base.told("brief", 8 * HOUR),
            {**typed("design it", 1), "created_at": base.time.time() - 7 * HOUR},
            base.ending("USER NEEDED: choose A or B", 6 * HOUR),
        ]
    )
    registry = base.follows(tmp_path, "d1")
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    base.supervised(
        og, registry, monkeypatch, 3, notify="cos", console=True, direct_idle_after=9 * HOUR
    )
    og.histories["d1"].append(
        base.ending("Done: chose A", HOUR)
    )  # a turn the manager already reads
    base.supervised(
        og, registry, monkeypatch, 3, notify="cos", console=True, direct_idle_after=HOUR // 2
    )
    assert idle_events(og) == []
