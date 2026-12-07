"""#3716: an owner's message must not mute a lead's own due deadline, and ``owner_turn`` expires with
the turn that answers the owner's message."""

import time
from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401  (the fixtures apply here by name)

omnigent_agent = base.omnigent_agent
typed = base.typed
CARD_ANSWER = "[answer to question_abc123]\nA: approve the spec"


def due_in_past() -> str:
    return time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(time.time() - 60))


def waiting(*between: dict) -> tuple[str, base.Lead]:
    due = due_in_past()
    return due, base.Lead(
        base.told("brief", 4000),
        *between,
        base.ending(f"STILL WORKING: waiting on until {due}", 3600),
    )


def woken(og: base.Lead, due: str) -> bool:
    return omnigent_agent.LEAD_WAKE.format(time=due) in [t for s, t in og.inbox if s == "a"]


@pytest.mark.parametrize(
    "owner_said",
    [typed(CARD_ANSWER, 1), typed("looks good, go on", 1)],
    ids=["card answer", "owner message"],
)
def test_a_due_deadline_wakes_the_lead_after_an_owner_message(
    owner_said: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    due, og = waiting(owner_said)
    base.supervised(
        og, base.following(tmp_path), monkeypatch, 1, notify="cos", console=True, fyi="post"
    )
    assert woken(og, due)


def test_a_due_deadline_wakes_a_direct_lead_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = base.following(tmp_path)
    assert omnigent_agent.mark_direct(registry, "a", True)
    due, og = waiting(typed("looks good, go on", 1))
    base.supervised(og, registry, monkeypatch, 1, notify="cos", console=True, fyi="post")
    assert woken(og, due)


def test_an_owner_turn_lead_quiet_after_its_wake_reaches_its_manager() -> None:
    route = lambda **e: omnigent_agent.route(
        {"kind": "deadline", "wait": "until 2026-12-07T11:29Z", "owner_turn": True, **e},
        lambda: pytest.fail("no model"),
    )[1]
    assert route(due=True) == "wake"
    assert route() == "act"  # the wake's follow-up: no progress, the manager is told


def test_the_owner_turn_ends_with_the_turn_that_answered_the_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0)
    registry = base.following(tmp_path)
    og = base.Lead(base.told("brief", 600), typed("how is it going?", 1))
    og.histories["a"].append(base.ending("USER NEEDED: pick A or B", 0))
    base.supervised(og, registry, monkeypatch, 3, notify="cos", console=True)
    assert base.posted(og) == []  # the turn that answers the owner is theirs (#2824, #371)

    og.histories["a"].append(base.ending("USER NEEDED: confirm C", 0))  # no new owner message
    base.supervised(og, registry, monkeypatch, 3, notify="cos", console=True)
    assert any("turn ended USER NEEDED" in p for p in base.posted(og))


def test_a_card_answer_is_not_the_owner_driving_the_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0)
    og = base.Lead(base.told("brief", 600), typed(CARD_ANSWER, 1))
    og.histories["a"].append(base.ending("USER NEEDED: confirm C", 0))
    base.supervised(og, base.following(tmp_path), monkeypatch, 3, notify="cos", console=True)
    assert any("turn ended USER NEEDED" in p for p in base.posted(og))


def test_an_owner_driven_lead_with_an_ordinary_deadline_is_still_recorded() -> None:
    # only a timed wait's own time is the lead's to be woken for; the owner reads the rest
    event = {"kind": "deadline", "owner_turn": True, "wait": "unknown", "nudged": False}
    assert omnigent_agent.route(event, lambda: pytest.fail("model"))[1] == "record"
    event = {"kind": "deadline", "direct": True, "wait": "CI"}
    assert omnigent_agent.route(event, lambda: pytest.fail("model"))[1] == "record"


def test_a_direct_lead_with_a_due_timed_wait_and_no_runner_is_revived(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = base.direct_lead(tmp_path)
    due = due_in_past()
    og = base.Lead(
        base.told("brief", 4000), base.ending(f"STILL WORKING: waiting on until {due}", 3600)
    )
    og.offline.add("a")
    base.supervised(og, registry, monkeypatch, 3, notify="cos", console=True)
    assert og.retried == ["a"]


def test_a_cloud_lead_s_explicit_timed_wait_is_not_erased_before_routing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the build is its own run, which wakes no cloud session; the `Waits: until` trailer is its timer, which does
    registry = base.direct_lead(tmp_path)
    due = due_in_past()
    text = f"STILL WORKING: waiting on the build.\n\n{omnigent_agent.wait_line(['until', due])}"
    og = base.Lead(base.told("brief", 4000), base.ending(text, 3600))
    og.snap = dict(base.CLOUD_RECORD)
    base.supervised(og, registry, monkeypatch, 3, notify="cos", console=True)
    assert woken(og, due)
