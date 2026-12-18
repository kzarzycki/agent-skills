"""omnigent_agent.py: a lead parked on an owner card its manager holds is no stall (#4661)."""

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    Lead,
    ending,
    following,
    no_model,
    no_sleep,
    posted,
    skewed,
    supervised,
    told,
)

omnigent_agent = base.omnigent_agent

CARD = {
    "elicitation_id": "question_4e46ab",
    "params": {"policy_name": "sys_ask_user_question", "message": "Land it?"},
}
END = "STILL WORKING: waiting on owner's card question_4e46ab (item 6), which the PM will relay"


def wrapped(tree: dict) -> object:
    class Og:
        def info(self, sid: str) -> dict:
            return tree.get(sid, {})

    return omnigent_agent.Uncarded(Og())


def test_card_on_manager_is_a_wait_for_its_lead() -> None:
    og = wrapped({"lead": {"created_by_session_id": "pm"}, "pm": {"pending_elicitations": [CARD]}})
    assert omnigent_agent.waits_on_card(og, "lead", END) is True
    # the card id is not named: the creator's open card still holds while the end asks the owner
    assert omnigent_agent.waits_on_card(og, "lead", "USER NEEDED: land it?") is True
    assert omnigent_agent.waits_on_card(og, "lead", "DONE: landed. USER NEEDED: x") is False
    assert omnigent_agent.waits_on_card(og, "lead", "STILL WORKING: building") is False


def test_owners_card_wording_is_an_owner_ask() -> None:
    for line in (
        END,
        "STILL WORKING: waiting on owners card question_4e46ab",
        "waits on card question_4e46ab",
        "waiting on the owner's card",
    ):
        assert omnigent_agent.asks_owner(line), line
    assert not omnigent_agent.asks_owner("> waiting on owner's card")


def test_card_answered_resumes() -> None:
    tree = {"lead": {"created_by_session_id": "pm"}, "pm": {"pending_elicitations": [CARD]}}
    assert omnigent_agent.waits_on_card(wrapped(tree), "lead", END) is True
    tree["pm"] = {}  # answered or withdrawn: the wait ends and the stall rules act again
    assert omnigent_agent.waits_on_card(wrapped(tree), "lead", END) is False


CARD_ID32 = "question_" + "4e46ab12" * 4
HEX_CARD = {**CARD, "elicitation_id": CARD_ID32}
PARKED = f"STILL WORKING: waiting on owner's card {CARD_ID32} (item 6), which the PM will relay"


class OnManager(Lead):
    """A followed lead ``a`` created by ``pm``, whose open card ``self.pm`` holds."""

    def __init__(self, *items: dict) -> None:
        super().__init__(*items)
        self.snap = {"created_by_session_id": "pm"}
        self.pm: dict = {"pending_elicitations": [HEX_CARD]}

    def info(self, sid: str) -> dict:
        return dict(self.pm) if sid == "pm" else super().info(sid)


def run_parked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, og: OnManager, until: dict
) -> list[str]:
    registry = following(tmp_path)
    offset = skewed(monkeypatch)
    supervised(
        og,
        registry,
        monkeypatch,
        len(until) + 1,
        lambda poll: offset.__setitem__(0, until[poll]),
        notify="cos",
        console=True,
        fyi="post",
    )
    return [p.split("\n")[0] for p in posted(og) if p.startswith("Supervisor: ")]


def test_card_on_manager_raises_no_supervisor_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = OnManager(told("brief", 800), ending(PARKED, 600))
    lines = run_parked(tmp_path, monkeypatch, og, {1: 301.0, 2: 601.0, 3: 4000.0})
    assert [x for x in lines if "no progress" in x or "wedged" in x or "revive" in x] == []


def test_card_answered_resumes_the_no_progress_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = OnManager(told("brief", 800), ending(PARKED, 600))
    og.pm = {}  # answered: the lead is no longer parked
    lines = run_parked(tmp_path, monkeypatch, og, {1: 301.0, 2: 601.0})
    assert any("no progress 20m" in x for x in lines), lines


def test_card_on_manager_offline_runner_is_no_revive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for answered in (False, True):
        sub = tmp_path / str(answered)
        sub.mkdir()
        og = OnManager(told("brief", 800), ending(PARKED, 600))
        og.snap["runner_online"] = False
        og.pm = {} if answered else og.pm
        run_parked(sub, monkeypatch, og, {1: 301.0, 2: 601.0, 3: 4000.0})
        assert ("a" in og.retried) is answered, og.retried


def test_card_on_manager_wedged_turn_is_no_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pending = [{"created_at": 1.0, "text": "x"}]
    for answered in (False, True):
        sub = tmp_path / str(answered)
        sub.mkdir()
        og = OnManager(told("brief", 800), ending(PARKED, 600))
        og.snap["pending_inputs"] = pending
        og.pm = {} if answered else og.pm
        lines = run_parked(sub, monkeypatch, og, {1: 301.0, 2: 601.0, 3: 4000.0})
        assert any("wedged turn" in x for x in lines) is answered, lines


def test_card_on_manager_names_a_card_on_any_session_read() -> None:
    """A named card open on a peer that is no ancestor, but was read (a notify session), counts without owner wording."""
    og = wrapped({"lead": {}, "peer": {"pending_elicitations": [CARD]}})
    og.info("peer")  # read by the supervisor elsewhere: the card is kept
    for end in (
        "Waits: card question_4e46ab",
        "STILL WORKING: waiting on question_4e46ab (item 6)",
    ):
        assert omnigent_agent.waits_on_card(og, "lead", end) is True, end
    assert omnigent_agent.waits_on_card(og, "lead", "Waits: card question_other") is False


def test_card_on_manager_survives_an_unreadable_creator() -> None:
    class Og:
        def info(self, sid: str) -> dict:
            if sid == "aaa_gone":
                raise omnigent_agent.Fail("gone")
            return {"pm": {"pending_elicitations": [CARD]}}.get(sid) or {
                "labels": {omnigent_agent.OMNIGENT_CREATOR_LABEL: "aaa_gone"},
                "created_by_session_id": "pm",
            }

    og = omnigent_agent.Uncarded(Og())
    assert omnigent_agent.waits_on_card(og, "lead", "USER NEEDED: owner") is True


def test_the_status_line_writer_and_the_supervisor_share_the_card_pattern() -> None:
    text = f"STILL WORKING: waiting on owner's card {CARD_ID32}"
    assert omnigent_agent.wait_of(text) == f"card {CARD_ID32}"
    assert omnigent_agent.CARD_REF.search(text).group(1) == CARD_ID32
    assert omnigent_agent.asks_owner(f"waits on card {CARD_ID32}")
    assert not omnigent_agent.asks_owner("waits on card")
