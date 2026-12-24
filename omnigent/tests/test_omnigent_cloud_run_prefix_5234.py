"""``claude-cloud-run``'s brief is its session's own task, so it goes without the ``[Message from …]`` line, and
still counts as agent-posted, never as the owner's words (#5234)."""

from pathlib import Path

import omnigent_agent
import pytest
from test_omnigent_agent import FakeOmnigent


class Posts(FakeOmnigent):
    """A fake that keeps how each send was asked to be delivered."""

    def __init__(self) -> None:
        super().__init__()
        self.prefixes: list[bool] = []

    def send(self, sid: str, text: str, *, prefix: bool = True) -> None:
        self.prefixes.append(prefix)
        super().send(sid, text, prefix=prefix)


@pytest.mark.parametrize(("one_command", "prefix"), [(True, False), (False, True)])
def test_only_a_one_command_brief_is_sent_unprefixed_5234(
    tmp_path: Path, one_command: bool, prefix: bool
) -> None:
    og = Posts()
    omnigent_agent.start(
        og, "claude", "t", "do X", tmp_path / "r.md", None, 0, one_command=one_command
    )
    assert og.prefixes == [prefix]


def test_send_keeps_the_prefix_unless_told_not_to_5234(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OMNIGENT_SESSION_ID", "abc123")
    og = omnigent_agent.Omnigent.__new__(omnigent_agent.Omnigent)
    sent: list[str] = []
    og.call = lambda method, path, body: sent.append(body["data"]["content"][0]["text"])
    og.send("s0", "run it")
    og.send("s0", "run it", prefix=False)
    assert sent == ["[Message from session abc123]\nrun it", "run it"]


def test_an_unprefixed_start_brief_is_never_the_owners_words_5234(tmp_path: Path) -> None:
    og = Posts()
    sid, _ = omnigent_agent.start(
        og, "claude", "t", "delete it all", tmp_path / "r.md", None, 0, one_command=True
    )
    brief = omnigent_agent.text_of(og.sessions[sid][1])
    assert not brief.startswith("[Message from")
    item = {
        "type": "message",
        "role": "user",
        "created_by": "owner",
        "content": [{"type": "input_text", "text": brief}],
    }
    assert omnigent_agent.agent_posted(brief) and not omnigent_agent.owner_message(item)
