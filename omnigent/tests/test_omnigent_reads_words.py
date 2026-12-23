"""omnigent_agent.py reads a session's own words: its ending, its `STILL WORKING`, an ask for the owner, who typed a
message, and the issues a title names. What the retired supervisor's tests held of these (#4290)."""

import pytest
import test_omnigent_agent as base

omnigent_agent = base.omnigent_agent

END = "STILL WORKING: waiting on owner's card question_4e46ab (item 6), which the PM will relay"
BLOCK = """STILL WORKING:
- lead A: building the fix for #N.

No USER NEEDED items.

DONE:
- nudged lead A.

Waits: supervisor"""


def test_owners_card_wording_is_an_owner_ask() -> None:
    for line in (
        END,
        "STILL WORKING: waiting on owners card question_4e46ab",
        "waits on card question_4e46ab",
        "waiting on the owner's card",
    ):
        assert omnigent_agent.asks_owner(line), line
    assert not omnigent_agent.asks_owner("> waiting on owner's card")


def test_the_issue_block_is_no_done_report() -> None:
    assert omnigent_agent.ending_of(BLOCK) is None


def test_user_needed_after_a_still_working_block_wins() -> None:
    assert omnigent_agent.ending_of("STILL WORKING: a\n\nUSER NEEDED: pick one") == "USER NEEDED"


def test_parked_first_and_a_plain_still_working_are_unchanged() -> None:
    assert omnigent_agent.ending_of("PARKED: no capacity") == "PARKED"
    assert omnigent_agent.ending_of("STILL WORKING: waiting on the verifier") is None


def test_line_start_still_working_is_found_2629():
    assert omnigent_agent.still_start("x\nSTILL WORKING: waiting on CI") == 2
    assert omnigent_agent.still_start("```\nSTILL WORKING: a\n```") < 0


def test_owner_talked_does_not_count_a_tool_message_from_a_session() -> None:
    og = base.Fleet(
        a=[base.typed("[Message from session abc]\nstatus?", 1)], b=[base.typed("status?", 1)]
    )
    assert not omnigent_agent.owner_talked(og, "a", {})
    assert omnigent_agent.owner_talked(og, "b", {})


@pytest.mark.parametrize(
    "title",
    [
        "Lead: o/r#101 & #102",
        "Lead: o/r#101/#102",
        "Lead: o/r#101, #102",
        "Lead: r#101 (P1) & #102",
        "Lead: https://github.com/o/r/issues/101 & #102",
    ],
)
def test_a_lead_title_naming_its_repo_once_covers_every_issue_it_lists(title: str) -> None:
    """Even where a bare `#N` alone wouldn't count (a lead in another workspace), it continues the list a ref of the
    repo opened."""
    assert omnigent_agent.issue_refs(title, "o/r", allow_bare=False) == {101, 102}
    assert omnigent_agent.issue_refs(title, "o/r") == {101, 102}


def test_a_list_another_repo_opens_stays_out_where_bare_refs_do() -> None:
    assert omnigent_agent.issue_refs("Lead: x/y#101 & #102", "o/r", allow_bare=False) == set()
    assert omnigent_agent.issue_refs("Lead: other#101 & #102", "o/r", allow_bare=False) == set()
    assert omnigent_agent.issue_refs("Lead: #101 & #102", "o/r", allow_bare=False) == set()
    assert omnigent_agent.issue_refs("Lead: #101/#102", "o/r") == {101, 102}
