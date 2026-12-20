"""#4773: a wedged-turn post is made from a re-read of the session, not the poll's snapshot."""

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401
from test_omnigent_queue_rejects import omnigent_agent
from test_omnigent_supervise_3697 import FullLeads


class Resumes(FullLeads):
    """A running lead whose foreground call returned after the poll read it: the next read shows it."""

    def __init__(self, **histories: list[dict]) -> None:
        super().__init__(**histories)
        self.reads = 0

    def items(self, sid: str) -> list[dict]:
        self.reads += 1
        items = list(super().items(sid))
        if self.reads > 1:
            items.append(base.ending("carried on", 0))
        return items


def _wedged_posts(og: FullLeads, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "w1")
    og.snaps["w1"] = {
        "status": "running",
        "pending_inputs": [{"content": [{"text": "status update?"}]}],
    }
    base.supervised(og, registry, monkeypatch, 1, notify="cos", console=True)
    return [p for p in base.posted(og) if "wedged turn" in p]


def test_wedged_turn_stands_down_when_the_session_moved_since_the_poll(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = Resumes(w1=[base.told("brief", 2000), base.ending("Working on fix", 1000)])
    assert _wedged_posts(og, tmp_path, monkeypatch) == []


def test_wedged_turn_still_posts_when_the_re_read_shows_no_activity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = FullLeads(w1=[base.told("brief", 2000), base.ending("Working on fix", 1000)])
    assert len(_wedged_posts(og, tmp_path, monkeypatch)) == 1
