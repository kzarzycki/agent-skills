"""A session's own compaction and a card answer are no owner talk (#4022)."""

from __future__ import annotations

import pytest
from test_omnigent_agent import no_model, no_sleep  # noqa: F401  (the fixtures apply here by name)
from test_omnigent_sweep import (
    REPLY,
    START,
    Swept,
    omnigent_agent,
    run,
    said,
)

RESUME = "[sys_compact resume] Read /work/tmp/loop/x.report.md and the brief, then continue the open items."
COMPACT = "/compact Keep only the open items; the report holds the full state."
ANSWER = "[answer to question_30e9e177] yes, go with the first option"


@pytest.fixture
def og(monkeypatch: pytest.MonkeyPatch) -> Swept:
    monkeypatch.setattr(omnigent_agent, "own_id", lambda: "me")
    return Swept()


def test_compaction_and_a_card_answer_are_no_talk_but_typed_words_are(og: Swept) -> None:
    og.add("lead", idle_hours=2)
    og.labels["lead"] = {"omnigent.created_by_session_id": "cos"}
    quiet = [
        START,
        said("Work on #1. Read the brief.", 1),
        REPLY,
        said(COMPACT, 2),
        said(RESUME, 3),
    ]
    og.add("compacted", history=[*quiet, REPLY, said(ANSWER, 4), REPLY])
    og.labels["compacted"] = {"omnigent.created_by_session_id": "cos"}
    og.add("typed", history=[*quiet, REPLY, said("why that one?", 4), REPLY])
    og.labels["typed"] = {"omnigent.created_by_session_id": "cos"}
    _, talked, _ = run(og)
    assert [t["id"] for t in talked] == ["typed"]
    assert sorted(og.archived) == ["compacted"]


def test_a_lead_whose_newest_message_is_its_compaction_resume_is_not_owner_driven() -> None:
    lead = {"follow": True}
    for text in (RESUME, COMPACT, "/compact"):
        assert not omnigent_agent.owner_driving(
            lead, [said("Work on #1.", 1), REPLY, said(text, 2)]
        )
    assert omnigent_agent.owner_driving(lead, [said("Work on #1.", 1), REPLY, said("stop here", 2)])
    assert omnigent_agent.owner_driving(lead, [said("/compaction is what I meant", 2)])
