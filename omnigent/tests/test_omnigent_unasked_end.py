"""omnigent_agent.py: a USER NEEDED with no card (#1551)."""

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
    supervised,
    told,
)

omnigent_agent = base.omnigent_agent


def test_an_unasked_line_keys_the_owner_item_as_a_plain_turn_end_does() -> None:
    last = "\nlast message: USER NEEDED: q"
    plain = omnigent_agent.owner_item(f"a t: turn ended{last}")
    asked = omnigent_agent.owner_item(f"a t: {omnigent_agent.UNASKED_LINE}{last}")
    assert plain == asked == last.lstrip("\n")


CARD = {"elicitation_id": "question_1", "params": {"message": "Land it?"}}


@pytest.mark.parametrize(
    ("snap", "line"),
    [({}, omnigent_agent.UNASKED_LINE), ({"pending_elicitations": [CARD]}, "")],
)
def test_user_needed_with_no_card_is_its_own_event_and_with_one_the_card_alone_tells_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, snap: dict, line: str
) -> None:
    registry = following(tmp_path)
    og = Lead(told("brief", 60), ending("USER NEEDED: land it?", 1))
    og.snap = snap
    supervised(og, registry, monkeypatch, 3, notify="cos")
    news = [p for p in posted(og) if "asked its user" not in p]  # a card is told once, by itself
    # with a card open the end is not forwarded too: the card already reaches the owner (#1529)
    assert news == (
        [f"Supervisor: a t-a: {line}\nlast message: USER NEEDED: land it?"] if line else []
    )


@pytest.mark.parametrize("decisions", [False, True])
def test_the_unasked_kind_routes_to_the_manager_to_act_on(decisions: bool) -> None:
    """A USER NEEDED with no card is its manager's question (or a card the lead forgot), never one to forward as it
    stands: the manager asks the owner on its own card or sends the lead to its card (#2170). The small model is not
    asked, standing decisions or not; a direct lead and a repeat are recorded as any turn end."""
    event = {"kind": omnigent_agent.UNASKED, "line": "a: x", "last": "USER NEEDED: q"}
    event["decisions"] = decisions

    def ask() -> tuple[str, str]:
        raise AssertionError("the small model is not asked: the route is the rule's")

    got = omnigent_agent.route(event, ask)
    assert got == omnigent_agent.route({**event, "kind": "ended"}, ask) and got[:2] == (
        "rule",
        "act",
    )
    for extra in ({"direct": True}, {"repeat": True}):
        assert omnigent_agent.route({**event, **extra}, ask)[1] == "record"


@pytest.mark.parametrize(
    ("text", "info", "carded", "expected"),
    [
        ("USER NEEDED: q", {}, False, True),
        ("USER NEEDED: q", {"pending_elicitations": [CARD]}, False, False),
        ("USER NEEDED: q", {}, True, False),
        ("DONE: shipped", {}, False, False),
        ("STILL WORKING: waiting on CI", {}, False, False),
    ],
)
def test_unasked_end_wants_a_user_needed_ending_and_no_card(
    text: str, info: dict, carded: bool, expected: bool
) -> None:
    items = [ending(text, 1)]
    assert omnigent_agent.unasked_end(None, "a", info, items, carded) is expected


def test_a_cloud_lead_brief_says_its_manager_runs_the_verifier_and_a_host_lead_brief_does_not() -> (
    None
):
    def brief(cloud: bool, top_level: bool = True) -> str:
        return omnigent_agent.first_message(cloud, top_level, None, "r.md", None, "do X")

    line = omnigent_agent.CLOUD_LEAD_VERIFIER
    assert "READY FOR VERIFIER: PR #<n> head <sha>" in line
    assert brief(True).count(line) == 1
    assert line not in brief(False)  # a host lead starts its own verifier
    assert line not in brief(True, top_level=False)  # a cloud worker is no lead


def wrapped(og: object) -> object:
    """The client as ``supervise_registry`` holds it: ``Recorded(Uncarded(og))``."""
    return omnigent_agent.Recorded(omnigent_agent.Uncarded(og))


def test_unasked_end_counts_a_named_card_open_on_the_parent() -> None:
    """#2145: a lead ending USER NEEDED on a card its parent posted raises no unasked event."""
    parent_card = {**CARD, "elicitation_id": "question_abc123"}

    class Og:
        def info(self, sid: str) -> dict:
            return {"pending_elicitations": [parent_card]} if sid == "p" else {}

    child = {"parent_session_id": "p"}
    named = [ending("USER NEEDED: owner's answer on card question_abc123", 1)]
    assert omnigent_agent.unasked_end(wrapped(Og()), "c", child, named, False) is False
    other = [ending("USER NEEDED: owner's answer on card question_zzz", 1)]
    assert omnigent_agent.unasked_end(wrapped(Og()), "c", child, other, False) is True
    answered = {"parent_session_id": "q"}  # the card is gone once answered: events resume
    assert omnigent_agent.unasked_end(wrapped(Og()), "c", answered, named, False) is True


def test_unasked_end_counts_a_named_card_open_on_a_top_level_leads_creator() -> None:
    """#2145: a ``--top-level`` lead has no parent; its creator's open card counts, up a chain too."""
    card = {**CARD, "elicitation_id": "question_top1"}
    tree = {
        "m": {"pending_elicitations": [card]},
        "mid": {"parent_session_id": "m"},
    }

    class Og:
        def info(self, sid: str) -> dict:
            return tree.get(sid, {})

    lead = {"labels": {omnigent_agent.OMNIGENT_CREATOR_LABEL: "mid"}}
    named = [ending("USER NEEDED: owner's answer on card question_top1", 1)]
    assert omnigent_agent.unasked_end(wrapped(Og()), "c", lead, named, False) is False
    assert omnigent_agent.unasked_end(wrapped(Og()), "c", {}, named, False) is True


def test_unasked_end_counts_a_card_open_on_the_notify_session() -> None:
    """#2145: a top-level lead has no parent link; the manager the supervisor reports to holds the card."""
    card = {**CARD, "elicitation_id": "question_mgr1"}
    tree = {"m": {"pending_elicitations": [card]}, "gp": {"pending_elicitations": [card]}}
    tree["m2"] = {"parent_session_id": "gp"}

    class Og:
        def info(self, sid: str) -> dict:
            return tree.get(sid, {})

    named = [ending("USER NEEDED: owner's answer on card question_mgr1", 1)]
    assert omnigent_agent.unasked_end(wrapped(Og()), "c", {}, named, False, "m") is False
    assert (
        omnigent_agent.unasked_end(wrapped(Og()), "c", {}, named, False, "m2") is False
    )  # via its parent
    tree["m"], tree["gp"] = {}, {}  # answered: the usual event resumes
    assert omnigent_agent.unasked_end(wrapped(Og()), "c", {}, named, False, "m") is True
    assert omnigent_agent.unasked_end(wrapped(Og()), "c", {}, named, False, None) is True


def test_unasked_end_sees_cards_an_uncarded_wrapper_set_apart() -> None:
    """#2145: supervise reads sessions through Uncarded, which moves each question card out of
    pending_elicitations into ``cards``; a card open on the notify session or a parent still counts."""
    card = {
        **CARD,
        "elicitation_id": "question_wrap1",
        "params": {"policy_name": "sys_ask_user_question"},
    }

    class Raw:
        def info(self, sid: str) -> dict:
            return {"pending_elicitations": [card]} if sid in ("m", "p") else {}

    og = omnigent_agent.Uncarded(Raw())
    named = [ending("USER NEEDED: owner's answer on card question_wrap1", 1)]
    assert omnigent_agent.unasked_end(og, "c", {}, named, False, "m") is False
    assert omnigent_agent.unasked_end(og, "c", {"parent_session_id": "p"}, named, False) is False
    assert omnigent_agent.unasked_end(og, "c", {}, named, False, "other") is True


def test_unasked_end_through_recorded_uncarded_as_supervise_calls_it() -> None:
    """#2145 verifier repro: the lead's own look, its ``carded`` flag and the notify session, all read
    through ``Recorded(Uncarded(...))``, as supervise_registry does."""
    card = {"elicitation_id": "question_abc123", "params": {"policy_name": "sys_ask_user_question"}}
    tree = {"m": {"pending_elicitations": [card]}, "c": {}}

    class Og:
        def info(self, sid: str) -> dict:
            return tree.get(sid, {})

    rec = wrapped(Og())
    named = [ending("USER NEEDED: owner answer on card question_abc123", 1)]
    carded = bool(getattr(rec, "cards", {}).get("c"))
    assert omnigent_agent.unasked_end(rec, "c", rec.info("c"), named, carded, "m") is False
    tree["m"] = {}
    assert omnigent_agent.unasked_end(rec, "c", rec.info("c"), named, carded, "m") is True


def test_unasked_end_counts_a_card_naming_the_pr_the_lead_names() -> None:
    """#2954: a lead ending USER NEEDED on a PR its manager's open card names raises no unasked event."""
    card = {
        "elicitation_id": "question_land1",
        "params": {"policy_name": "sys_ask_user_question", "message": "Land #2954?"},
    }
    tree = {"m": {"pending_elicitations": [card]}, "c": {}}

    class Og:
        def info(self, sid: str) -> dict:
            return tree.get(sid, {})

    rec = wrapped(Og())
    named = [ending("USER NEEDED: PR #2954 waits on the owner's go", 1)]
    elsewhere = [ending("USER NEEDED: PR #77 waits on the owner's go", 1)]
    assert omnigent_agent.unasked_end(rec, "c", rec.info("c"), named, False, "m") is False
    assert omnigent_agent.unasked_end(rec, "c", rec.info("c"), elsewhere, False, "m") is True
    tree["m"] = {}  # closed
    assert omnigent_agent.unasked_end(rec, "c", rec.info("c"), named, False, "m") is True


def test_unasked_end_keeps_the_repository_of_a_qualified_pr() -> None:
    """#2954 F2: a card on other/r#12 or its URL does not satisfy a wait on o/r#12."""
    card = {
        "elicitation_id": "question_x1",
        "params": {"policy_name": "sys_ask_user_question", "message": "Land other/r#12?"},
    }
    tree = {"m": {"pending_elicitations": [card]}, "c": {}}

    class Og:
        def info(self, sid: str) -> dict:
            return tree.get(sid, {})

    rec = wrapped(Og())
    for said in ("USER NEEDED: Land o/r#12", "USER NEEDED: https://github.com/o/r/pull/12"):
        assert omnigent_agent.unasked_end(rec, "c", {}, [ending(said, 1)], False, "m") is True
    same = [ending("USER NEEDED: Land other/r#12", 1)]
    assert omnigent_agent.unasked_end(rec, "c", {}, same, False, "m") is False
