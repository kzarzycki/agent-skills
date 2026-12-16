"""A question card id in a wait is no session id (#4542)."""

from __future__ import annotations

from test_omnigent_agent import omnigent_agent

HEX = "061eb8ca26bf69ec79ef300e209da4f7"


def test_question_id_names_no_session():
    text = f'STILL WORKING: waiting on the "Review" card (question_{HEX})'
    assert omnigent_agent.named_of(text) == []
    assert HEX not in omnigent_agent.wait_of(text).replace(f"question_{HEX}", "")
    assert omnigent_agent.wait_of(text) == f"card question_{HEX}"


def test_links_and_bare_ids_still_name_a_session():
    assert omnigent_agent.named_of(f"STILL WORKING: waiting on https://h/c/{HEX}") == [HEX]
    assert omnigent_agent.named_of(f"STILL WORKING: waiting on {HEX}") == [HEX]
    assert omnigent_agent.wait_of(f"STILL WORKING: waiting on {HEX}") == HEX
