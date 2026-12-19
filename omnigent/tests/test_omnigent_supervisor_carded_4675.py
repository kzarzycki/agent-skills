"""omnigent_agent.py: an unrelated owner card on the manager no longer swallows a leaf lead's hand-over (#4675)."""

from pathlib import Path

import pytest
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    Lead,
    ending,
    following,
    no_model,
    no_sleep,
    skewed,
    supervised,
    told,
)

PM = "9" * 32
CARD_ID = "question_" + "ab12cd34" * 4


def card(message: str, eid: str = "question_pm1") -> dict:
    return {"elicitation_id": eid, "params": {"message": message}}


class Carded(Lead):
    """A followed leaf lead ``a`` whose manager ``PM`` holds the open ``cards``."""

    def __init__(self, cards: list[dict], *items: dict) -> None:
        super().__init__(*items)
        self.snap = {"status": "idle"}
        self.cards = cards

    def info(self, sid: str) -> dict:
        info = super().info(sid)
        return {**info, "pending_elicitations": self.cards} if sid == PM else info


def acts_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cards: list[dict], wait: str
) -> list[str]:
    registry = following(tmp_path)
    og = Carded(cards, told("brief", 600), ending(f"STILL WORKING: {wait}. Report: a.md", 400))
    offset = skewed(monkeypatch)
    supervised(
        og,
        registry,
        monkeypatch,
        3,
        lambda poll: offset.__setitem__(0, 400.0 * poll),
        notify=PM,
        console=True,
    )
    return [t for s, t in og.inbox if s == PM and "waits on its supervisor" in t]


def test_an_unrelated_card_on_the_manager_does_not_swallow_a_leaf_leads_hand_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    acts = acts_for(
        tmp_path,
        monkeypatch,
        [card("Approve the spec for #101?")],
        "waiting on the manager to relay PR #202",
    )
    assert acts and "[act]" in acts[0]


@pytest.mark.parametrize(
    ("cards", "wait"),
    [
        ([card("Land PR #202?")], "waiting on the manager to relay PR #202"),
        ([card("which?", CARD_ID)], f"waiting on the manager's answer to {CARD_ID}"),
        ([card("which?")], "waiting on the owner's card"),
    ],
)
def test_a_card_the_wait_names_or_asks_for_still_records_quietly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cards: list[dict], wait: str
) -> None:
    assert acts_for(tmp_path, monkeypatch, cards, wait) == []


@pytest.mark.parametrize("carded", [True, False])
def test_a_coordinator_waiting_on_its_supervisor_still_records_on_any_open_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, carded: bool
) -> None:
    """#2755: a coordinator (its registry line has ``leads=``) waits on any card open on the supervisor."""
    own = tmp_path / "a-leads.registry"
    own.write_text("")
    registry = tmp_path / "registry"
    registry.write_text(f"a={tmp_path / 'a.md'}\t{tmp_path / 'a.md.brief'}\tfollow\tleads={own}\n")
    cards = [card("Approve the spec for #101?")] if carded else []
    og = Carded(
        cards,
        told("brief", 600),
        ending("STILL WORKING: waiting on the manager to relay PR #202. Report: a.md", 400),
    )
    offset = skewed(monkeypatch)
    supervised(
        og,
        registry,
        monkeypatch,
        3,
        lambda poll: offset.__setitem__(0, 400.0 * poll),
        notify=PM,
        console=True,
    )
    acts = [t for s, t in og.inbox if s == PM and "waits on its supervisor" in t]
    assert bool(acts) is (not carded)
