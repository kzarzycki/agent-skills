"""omnigent_agent.py: a lead parked on an owner card its manager holds is no stall (#4661)."""

import test_omnigent_agent as base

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
