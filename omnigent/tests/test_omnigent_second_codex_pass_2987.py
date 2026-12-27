"""A second Codex verifier pass on a PR head an earlier verifier session already took is refused (#2987)."""

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    no_sleep,
)

omnigent_agent = base.omnigent_agent
VERIFIER = "/x/engineering-loop/verifier.md"
HEAD, NEW_HEAD = "a" * 40, "b" * 40
SESSIONS = "/v1/sessions?kind=any&include_archived=true&include_side_chats=true&limit=1000"


def earlier(head: str = HEAD, **extra) -> dict:
    labels = {"omni.role": "verifier", "omni.pr": "o/r#7", "omni.head": head}
    return {"id": "first", "status": "idle", "labels": labels, **extra}


def listing(og, *sessions: dict) -> None:
    real = og.call

    def call(method: str, path: str, *a):
        if method == "GET" and path == SESSIONS:
            return {"data": list(sessions)}
        return real(method, path, *a)

    og.call = call


def begin(og, tmp_path: Path, head: str, agent: str = "codex", monkeypatch=None):
    monkeypatch.setattr(omnigent_agent, "pr_head_sha", lambda ref: head if ref == "o/r#7" else "")
    return omnigent_agent.start(
        og,
        agent,
        "t",
        "do X",
        tmp_path / "r.md",
        VERIFIER,
        0,
        workspace=str(tmp_path),
        about=omnigent_agent.pr_ref("o/r#7"),
    )


@pytest.mark.parametrize("archived", [False, True])
def test_a_second_codex_start_on_the_same_head_is_refused_with_the_first_sessions_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archived: bool
) -> None:
    og = base.Posting()
    listing(og, earlier(archived=archived))
    with pytest.raises(
        omnigent_agent.Fail, match=rf"PR o/r#7 head {HEAD[:12]} .*{og.base}/c/first"
    ):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)
    assert not og.bodies  # no session was made


def test_a_new_head_still_starts_and_the_session_records_the_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Posting()
    listing(og, earlier())
    sid, _ = begin(og, tmp_path, NEW_HEAD, monkeypatch=monkeypatch)
    assert sid
    assert og.prs[-1] == "o/r#7"
    # the real Omnigent.create writes the label, not only the fake
    assert og.bodies[-1]["labels"]["omni.head"] == NEW_HEAD


@pytest.mark.parametrize(
    "other",
    [
        earlier(status="failed"),  # a pass that never ran
        earlier(status="errored"),
        earlier(status="cancelled"),
        earlier(labels={"omni.role": "worker", "omni.pr": "o/r#7", "omni.head": HEAD}),
        earlier(labels={"omni.role": "verifier", "omni.pr": "o/r#8", "omni.head": HEAD}),
        earlier(labels={"omni.role": "verifier", "omni.pr": "o/r#7"}),  # before heads were labelled
    ],
)
def test_no_other_session_blocks_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, other: dict
) -> None:
    og = base.Posting()
    listing(og, other)
    assert begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)[0]


def test_an_unread_head_or_a_non_codex_agent_is_not_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Posting()
    listing(og, earlier())
    assert begin(og, tmp_path, "", monkeypatch=monkeypatch)[
        0
    ]  # the head could not be read: the start goes on
    og2 = base.Posting()
    listing(og2, earlier())
    og2.harnesses["claude"] = "claude-native"
    assert begin(og2, tmp_path, HEAD, agent="claude", monkeypatch=monkeypatch)[0]


def test_a_running_first_session_is_refused_with_its_link_not_the_twin_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Posting()
    listing(og, earlier(status="running"))
    with pytest.raises(omnigent_agent.Fail, match=rf"head {HEAD[:12]} .*{og.base}/c/first"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)


def test_two_starts_within_a_second_leave_one_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both passed the first check; the one created later finds the earlier one and is abandoned."""
    og = base.Posting()
    rival = earlier(status="running", created_at="2026-12-03T10:00:00Z")
    me = {**earlier(status="running", created_at="2026-12-03T10:00:01Z"), "id": "s0"}
    calls = iter(
        [[], [rival, me]]
    )  # the check before the create sees none; the one after sees both
    real = og.call

    def call(method: str, path: str, *a):
        if method == "GET" and path == SESSIONS:
            return {"data": next(calls)}
        return real(method, path, *a)

    og.call = call
    monkeypatch.setattr(omnigent_agent, "running_twin", lambda *_: "")
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)
    assert og.archived == ["s0"]  # the later one was abandoned


@pytest.mark.parametrize("archived", [False, True])
@pytest.mark.parametrize("harness", ["claude", "claude-native", "claude-cloud"])
def test_an_earlier_claude_verifier_session_does_not_refuse_a_codex_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archived: bool, harness: str
) -> None:
    """A same-family fallback pass on the head leaves the cross-family Codex pass free to start (#4566)."""
    og = base.Posting()
    listing(og, earlier(archived=archived, harness=harness))
    assert begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)[0]


def test_an_earlier_codex_session_still_refuses_beside_a_claude_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Posting()
    claude = {**earlier(harness="claude"), "id": "claude-first"}
    codex = {**earlier(harness="codex"), "id": "codex-first"}
    listing(og, claude, codex)
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/codex-first"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)
