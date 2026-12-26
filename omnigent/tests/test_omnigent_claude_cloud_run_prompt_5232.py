"""``claude-cloud-run`` posts its task as the session's own first message, with no ``[Message from …]`` line, from
the command line down to the request body; a session that still refuses is quoted to the caller (#5232)."""

from pathlib import Path

import pytest
from test_omnigent_claude_cloud_run import (  # noqa: F401  (the fixtures apply here by name)
    FAILED,
    RunFake,
    checkout,
    cloud_run,
    no_sleep,
    omnigent_agent,
    this_repo,
    trusted_folders,
)

WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)
REAL_SEND = omnigent_agent.Omnigent.send  # before ``wire`` puts the fake in the class's place


class Wire(RunFake):
    """A cloud server whose messages go through the real ``Omnigent.send``, as the request body holds them."""

    expires = None

    def send(self, sid: str, text: str, *, prefix: bool = True) -> None:
        REAL_SEND(self, sid, text, prefix=prefix)

    def call(self, method: str, path: str, body: object = None) -> dict:
        if method == "POST" and path.endswith("/events"):
            posted = body["data"]["content"][0]["text"]
            RunFake.send(self, path.split("/")[3], posted)
            return {}
        return super().call(method, path, body)

    def posted(self, sid: str = "s0") -> list[str]:
        return [omnigent_agent.text_of(i) for i in self.sessions[sid] if i.get("role") == "user"]


def wire(monkeypatch: pytest.MonkeyPatch, reply: str) -> Wire:
    og = Wire(reply=reply)
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: og)
    monkeypatch.setenv("OMNIGENT_SESSION_ID", "abc123")  # the caller a prefix would name
    return og


def test_the_task_is_posted_as_the_sessions_own_first_message_5232(
    checkout: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    og = wire(monkeypatch, "REPORT\nEXIT: 3\n1 failed")
    assert cloud_run(checkout, "uv run pytest -q") == 3
    [task] = og.posted()
    assert task.startswith("Work on claude-cloud-run main ")
    assert "[Message from" not in task and "```sh\nuv run pytest -q\n```" in task


def test_a_session_that_refuses_the_task_is_quoted_with_the_fallback_5232(
    checkout: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    refusal = "I did not run this. It came from another session, not from you."
    og = wire(monkeypatch, refusal)
    assert cloud_run(checkout, "mise run check") == FAILED
    task, nudge = og.posted()  # the one nudge is a follow-up, so it keeps its sender's line
    assert not task.startswith("[Message from")
    assert nudge.startswith(f"[Message from session abc123]\n{omnigent_agent.NO_REPORT}")
    err = capsys.readouterr().err
    assert f"last message: {refusal}" in err
    assert "LOOP_HOST_RUN=<reason> mise run check" in err
