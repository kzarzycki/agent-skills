"""A second Codex verifier pass on a PR head an earlier verifier session already took is refused (#2987)."""

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401  (the fixtures apply here by name)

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
    assert og.heads[-1] == NEW_HEAD


@pytest.mark.parametrize(
    "other",
    [
        earlier(status="failed"),  # a pass that never ran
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
