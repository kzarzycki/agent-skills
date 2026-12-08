"""#3883: a session's own reminder, which the server delivers to it as a user message, is never the owner driving it,
so its DONE reaches the manager; and a DONE the owner drives still reaches the ``--notify`` session whose own turn
waits on that lead."""

import json
from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401

omnigent_agent = base.omnigent_agent
REMINDER = "[Reminder set for 2026-12-08 14:50 UTC] Check the PR 7 verifier: read its report"


def test_a_reminder_is_no_owner_message() -> None:
    assert not omnigent_agent.owner_message(base.typed(REMINDER, 1))
    assert not omnigent_agent.owner_message(base.typed(REMINDER.replace("14:50", "14:50:07"), 1))
    assert omnigent_agent.owner_message(base.typed("can you set a reminder for 14:50?", 1))
    lead = {"follow": True}
    assert not omnigent_agent.owner_driving(
        lead, [base.told("brief", 600), base.typed(REMINDER, 1)]
    )


def test_a_lead_woken_by_its_reminder_ends_done_to_the_manager(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = base.follows(tmp_path, "a")
    og = base.Leads(a=[base.told("brief", 600), base.typed(REMINDER, 1)])

    def done(poll: int) -> None:
        if poll == 1:
            og.histories["a"].append(base.ending("DONE: PR #7 merged", 0))

    base.supervised(og, registry, monkeypatch, 3, done, notify="cos", console=True)
    assert any("DONE: PR #7 merged" in t for t in base.posted(og)), og.inbox


@pytest.mark.parametrize(
    "wait, told",
    [
        ("STILL WORKING: waiting on lead a\nWaits: session a", True),
        ("STILL WORKING: on CI\nWaits: CI", False),
    ],
)
def test_a_direct_lead_s_done_reaches_the_manager_waiting_on_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wait: str, told: bool
) -> None:
    registry = base.follows(tmp_path, "a")
    assert omnigent_agent.mark_direct(registry, "a")
    og = base.Leads(a=[base.told("brief", 60)], cos=[base.told("brief", 600), base.ending(wait, 5)])

    def done(poll: int) -> None:
        if poll == 1:
            og.histories["a"].append(base.ending("DONE: PR #7 merged", 0))

    base.supervised(og, registry, monkeypatch, 3, done, notify="cos", console=True)
    line = "Supervisor: a t-a, the lead you wait on, ended: DONE: PR #7 merged"
    assert base.posted(og) == ([line] if told else [])


LEAD = "a" * 32


class Unread(base.Leads):
    def items(self, sid: str) -> list[dict]:
        raise omnigent_agent.Fail("HTTP 502")


@pytest.mark.parametrize(
    "wait, waits",
    [
        (f"Waits: session {LEAD}", True),
        (f"Waits: CI, session {LEAD}", True),  # the lead after another wait of the set
        (f"Waits: session {'b' * 32} and session {LEAD}", True),
        (f"Waits: session {'b' * 32}", False),
        ("Waits: CI", False),
        (f"waiting on lead {LEAD[:8]}", True),  # no trailer: the STILL WORKING line names it
        (
            f"lead {LEAD[:8]} is done, now CI\nWaits: CI",
            False,
        ),  # a trailer decides over the line's words
    ],
)
def test_session_waits_on_reads_every_item_of_the_wait_set(wait: str, waits: bool) -> None:
    text = wait if wait.startswith("waiting") else f"waiting on two things\n{wait}"
    og = base.Leads(cos=[base.ending(f"STILL WORKING: {text}", 5)])
    assert omnigent_agent.session_waits_on(og, "cos", LEAD) is waits
    assert not omnigent_agent.session_waits_on(base.Leads(cos=[]), "cos", LEAD)
    assert omnigent_agent.session_waits_on(
        Unread(cos=[]), "cos", LEAD
    )  # unread: told once too often, never lost


MANAGER = "b" * 32


class Replies(base.Leads):
    """The manager answers each post at once, as a live harness would, so no unanswered copy hides a second one."""

    def send(self, sid: str, text: str) -> None:
        super().send(sid, text)
        if sid == MANAGER:
            self.histories[sid].append(base.ending("Acknowledged", 0))


def test_a_waiter_that_is_also_the_notify_session_is_told_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The manager both waits on the lead and is the ``--notify`` session: one intent, one post."""
    registry = base.follows(tmp_path, LEAD, MANAGER, after={MANAGER: LEAD})
    assert omnigent_agent.mark_direct(registry, LEAD)
    og = Replies(
        **{
            LEAD: [base.told("brief", 60)],
            MANAGER: [
                base.told("brief", 600),
                base.ending(f"STILL WORKING: waiting\nWaits: session {LEAD}", 5),
            ],
        }
    )

    def done(poll: int) -> None:
        if poll == 1:
            og.histories[LEAD].append(base.ending("DONE: PR #7 merged", 0))

    base.supervised(og, registry, monkeypatch, 3, done, notify=MANAGER, console=True)
    assert [s for s, t in og.inbox if "DONE: PR #7 merged" in t] == [MANAGER]
    state = json.loads(registry.with_suffix(".state.json").read_text())
    assert [i["session"] for i in state["intents"] if "DONE: PR #7 merged" in i["text"]] == [
        MANAGER
    ]
