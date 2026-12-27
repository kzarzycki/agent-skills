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


def _mock_pr_api(
    monkeypatch: pytest.MonkeyPatch,
    reviews: list[dict],
    comments: list[dict],
    *,
    fail_comments: bool = False,
) -> None:
    import json

    answers = {
        "repos/o/r/pulls/7": json.dumps({"head": {"sha": HEAD}, "user": {"login": "author"}}),
        "repos/o/r/pulls/7/reviews": json.dumps(reviews),
        "repos/o/r/issues/7/comments": json.dumps(comments),
        "user": json.dumps({"login": "runner"}),
        "repos/o/r/collaborators/writer/permission": "write\n",
    }

    def fake_gh(*args: str, **_: object) -> str:
        path = args[2] if len(args) > 2 and args[1] == "--paginate" else args[1]
        if fail_comments and path.endswith("/comments"):
            raise omnigent_agent.Fail("gh api failed")
        if path in answers:
            return answers[path]
        raise omnigent_agent.Fail(f"unexpected gh call: {args}")

    monkeypatch.setattr(omnigent_agent, "gh", fake_gh)


def _codex_review(satisfied: str, submitted_at: str, pass_num: int = 1) -> dict:
    return {
        "commit_id": HEAD,
        "submitted_at": submitted_at,
        "user": {"login": "writer"},
        "body": f"Verifier (codex/terra-6.1/med), pass {pass_num} on abc\nVERDICT: 0 blocker\nSATISFIED: {satisfied}\n",
    }


def _comment(created_at: str, body: str = "Manual proof attached.", login: str = "author") -> dict:
    return {"created_at": created_at, "body": body, "user": {"login": login}}


def test_evidence_reverify_allows_fresh_codex_start_after_archived_satisfied_no_5470(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Posting()
    listing(og, earlier(archived=True, created_at="2026-12-27T00:55:00Z"))
    _mock_pr_api(
        monkeypatch,
        [_codex_review("no", "2026-12-27T01:00:00Z")],
        [_comment("2026-12-27T01:05:00Z")],
    )
    sid, _ = begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)
    assert sid


def test_evidence_reverify_refuses_when_no_newer_comment_or_at_verdict_time_5470(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Posting()
    listing(og, earlier(archived=True, created_at="2026-12-27T00:55:00Z"))
    _mock_pr_api(
        monkeypatch,
        [_codex_review("no", "2026-12-27T01:00:00Z")],
        [_comment("2026-12-27T01:00:00Z")],
    )
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)


def test_evidence_reverify_refuses_after_satisfied_yes_even_with_newer_comment_5470(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Posting()
    listing(og, earlier(archived=True, created_at="2026-12-27T00:55:00Z"))
    _mock_pr_api(
        monkeypatch,
        [_codex_review("yes", "2026-12-27T01:00:00Z")],
        [_comment("2026-12-27T01:05:00Z")],
    )
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)


def test_evidence_reverify_refuses_while_prior_pass_is_live_or_has_no_verdict_5470(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Live (non-archived) pass still blocks even if an earlier SATISFIED: no + comment exists
    og = base.Posting()
    listing(og, earlier(archived=False, status="running", created_at="2026-12-27T00:55:00Z"))
    _mock_pr_api(
        monkeypatch,
        [_codex_review("no", "2026-12-27T01:00:00Z")],
        [_comment("2026-12-27T01:05:00Z")],
    )
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)

    # Archived pass with NO recorded verdict on GitHub blocks even when a comment exists
    og2 = base.Posting()
    listing(og2, earlier(archived=True, created_at="2026-12-27T00:55:00Z"))
    _mock_pr_api(monkeypatch, [], [_comment("2026-12-27T01:05:00Z")])
    with pytest.raises(omnigent_agent.Fail, match=rf"{og2.base}/c/first"):
        begin(og2, tmp_path, HEAD, monkeypatch=monkeypatch)


def test_evidence_reverify_fails_closed_when_pr_comments_query_errors_5470(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Posting()
    listing(og, earlier(archived=True, created_at="2026-12-27T00:55:00Z"))
    _mock_pr_api(
        monkeypatch,
        [_codex_review("no", "2026-12-27T01:00:00Z")],
        [_comment("2026-12-27T01:05:00Z")],
        fail_comments=True,
    )
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)


def test_evidence_reverify_refuses_second_reverify_without_further_comment_after_second_verdict_5470(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Posting()
    s1 = {**earlier(archived=True, created_at="2026-12-27T00:55:00Z"), "id": "pass1"}
    s2 = {**earlier(archived=True, created_at="2026-12-27T01:06:00Z"), "id": "pass2"}
    listing(og, s1, s2)
    _mock_pr_api(
        monkeypatch,
        [
            _codex_review("no", "2026-12-27T01:00:00Z", pass_num=1),
            _codex_review("no", "2026-12-27T01:10:00Z", pass_num=2),
        ],
        [_comment("2026-12-27T01:05:00Z")],
    )
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/pass1"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)

    # Also refuses if s2 ran after proof1 without recording its verdict yet
    _mock_pr_api(
        monkeypatch,
        [_codex_review("no", "2026-12-27T01:00:00Z", pass_num=1)],
        [_comment("2026-12-27T01:05:00Z")],
    )
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/pass2"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)

    # Once a second evidence comment lands after v2, a fresh start is permitted
    _mock_pr_api(
        monkeypatch,
        [
            _codex_review("no", "2026-12-27T01:00:00Z", pass_num=1),
            _codex_review("no", "2026-12-27T01:10:00Z", pass_num=2),
        ],
        [_comment("2026-12-27T01:05:00Z"), _comment("2026-12-27T01:15:00Z")],
    )
    assert begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)[0]
