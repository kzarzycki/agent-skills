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


def _mock_pr_api(
    monkeypatch: pytest.MonkeyPatch,
    reviews: list[dict] | str,
    comments: list[dict] | str,
    *,
    fail_comments: bool = False,
    pull_obj: dict | None = None,
) -> None:
    import json

    pull = (
        pull_obj if pull_obj is not None else {"head": {"sha": HEAD}, "user": {"login": "author"}}
    )
    answers = {
        "repos/o/r/pulls/7": json.dumps(pull),
        "repos/o/r/pulls/7/reviews": reviews if isinstance(reviews, str) else json.dumps(reviews),
        "repos/o/r/issues/7/comments": (
            comments if isinstance(comments, str) else json.dumps(comments)
        ),
        "user": json.dumps({"login": "runner"}),
        "repos/o/r/collaborators/writer/permission": "write\n",
    }

    def fake_gh(*args: str, **_: object) -> str:
        if args[:2] == ("repo", "view"):
            return "o/r\n"
        path = args[2] if len(args) > 2 and args[1] == "--paginate" else args[1]
        if fail_comments and path.endswith("/comments"):
            raise omnigent_agent.Fail("gh api failed")
        if "--jq" in args and args[-1] == ".head.sha" and path == "repos/o/r/pulls/7":
            sha = pull.get("head", {}).get("sha", "") if isinstance(pull.get("head"), dict) else ""
            return f"{sha}\n"
        if path in answers:
            return answers[path]
        raise omnigent_agent.Fail(f"unexpected gh call: {args}")

    monkeypatch.setattr(omnigent_agent, "gh", fake_gh)


def _codex_review(
    satisfied: str,
    submitted_at: str | None,
    pass_num: int = 1,
    family: str = "codex/terra-6.1/med",
    extra_body: str = "",
) -> dict:
    item: dict = {
        "commit_id": HEAD,
        "user": {"login": "writer"},
        "body": f"Verifier ({family}), pass {pass_num} on abc\nVERDICT: 0 blocker\nSATISFIED: {satisfied}\n{extra_body}",
    }
    if submitted_at is not None:
        item["submitted_at"] = submitted_at
    return item


def _comment(
    created_at: str,
    body: str = "Manual: proof attached.",
    login: str = "author",
    updated_at: str | None = None,
) -> dict:
    item: dict = {"created_at": created_at, "body": body, "user": {"login": login}}
    if updated_at is not None:
        item["updated_at"] = updated_at
    return item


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


@pytest.mark.parametrize(
    "bad_created_at",
    [
        "MISSING",
        None,
        "",
        "not-a-timestamp",
        "2026-12-27T00:55:00",  # naive ISO timestamp
        1798333560000,  # millisecond epoch (must not raise ValueError)
        10**400,  # 401-digit integer (must not raise OverflowError)
        "0001-01-01T00:00:00+01:00",  # UTC underflow (must not raise OverflowError)
        "9999-12-31T23:59:59-01:00",  # UTC overflow (must not raise OverflowError)
        "2026-12-27T01:05:00Z",  # equal to evidence timestamp
    ],
)
def test_evidence_reverify_refuses_undated_invalid_or_equal_completed_session_5470(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_created_at: object
) -> None:
    og = base.Posting()
    sess = earlier(archived=True)
    if bad_created_at != "MISSING":
        sess["created_at"] = bad_created_at
    listing(og, sess)
    _mock_pr_api(
        monkeypatch,
        [_codex_review("no", "2026-12-27T01:00:00Z")],
        [_comment("2026-12-27T01:05:00Z")],
    )
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)


def test_evidence_reverify_rejects_status_edits_questions_same_family_yes_and_folded_override_5470(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Posting()
    listing(og, earlier(archived=True, created_at="2026-12-27T00:55:00Z"))

    # Plain status comment, edited comment, verifier question, and blank comment all refused
    for bad_comment in (
        _comment("2026-12-27T01:05:00Z", body="Still waiting for the simulator."),
        _comment(
            "2026-12-27T00:50:00Z",
            body="Manual: edited after verdict.",
            updated_at="2026-12-27T01:05:00Z",
        ),
        _comment("2026-12-27T01:05:00Z", body="## Verifier question\nManual: confirm?"),
        _comment("2026-12-27T01:05:00Z", body="   "),
    ):
        _mock_pr_api(monkeypatch, [_codex_review("no", "2026-12-27T01:00:00Z")], [bad_comment])
        with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
            begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)

    # Folded <details> containing SATISFIED: no cannot override visible SATISFIED: yes
    folded_yes = _codex_review(
        "yes",
        "2026-12-27T01:00:00Z",
        extra_body="\n<details><summary>Details</summary>\n\nSATISFIED: no\n\n</details>\n",
    )
    _mock_pr_api(monkeypatch, [folded_yes], [_comment("2026-12-27T01:05:00Z")])
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)

    # Same-family SATISFIED: yes vetoes even beside a prior SATISFIED: no
    _mock_pr_api(
        monkeypatch,
        [
            _codex_review("no", "2026-12-27T01:00:00Z", pass_num=1),
            _codex_review(
                "yes",
                "2026-12-27T01:02:00Z",
                pass_num=2,
                family="codex/test/high, same-family",
            ),
        ],
        [_comment("2026-12-27T01:05:00Z")],
    )
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)

    # Earlier SATISFIED: yes followed by later SATISFIED: no + proof still vetoes
    _mock_pr_api(
        monkeypatch,
        [
            _codex_review("yes", "2026-12-27T00:58:00Z", pass_num=1),
            _codex_review("no", "2026-12-27T01:00:00Z", pass_num=2),
        ],
        [_comment("2026-12-27T01:05:00Z")],
    )
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)

    # Head-stamped proof comment (Head: <sha>\nManual: ...) IS accepted
    _mock_pr_api(
        monkeypatch,
        [_codex_review("no", "2026-12-27T01:00:00Z")],
        [
            _comment(
                "2026-12-27T01:05:00Z", body=f"Head: {HEAD}\nManual: device passed. Log attached."
            )
        ],
    )
    assert begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)[0]


@pytest.mark.parametrize(
    "pull_obj,reviews,comments",
    [
        ({"user": {"login": "author"}}, None, None),  # missing head
        ({"head": {"sha": NEW_HEAD}, "user": {"login": "author"}}, None, None),  # mismatched head
        ({"head": {"sha": HEAD}, "user": {"login": ""}}, None, None),  # empty author login
        (None, "", None),  # blank reviews response
        (None, None, ""),  # blank comments response
    ],
)
def test_evidence_reverify_fails_closed_on_incomplete_pr_metadata_5470(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    pull_obj: dict | None,
    reviews: str | None,
    comments: str | None,
) -> None:
    og = base.Posting()
    listing(og, earlier(archived=True, created_at="2026-12-27T00:55:00Z"))
    _mock_pr_api(
        monkeypatch,
        [_codex_review("no", "2026-12-27T01:00:00Z")] if reviews is None else reviews,
        [_comment("2026-12-27T01:05:00Z")] if comments is None else comments,
        pull_obj=pull_obj,
    )
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)


def test_evidence_reverify_refuses_ambiguous_verdict_ordering_and_undated_review_5470(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Posting()
    listing(og, earlier(archived=True, created_at="2026-12-27T00:55:00Z"))
    # pass 2 at 01:01, proof at 01:05, folded pass 1 at 01:10 -> refused
    folded_v1 = {
        "user": {"login": "writer"},
        "created_at": "2026-12-27T01:10:00Z",
        "body": (
            f"## Verifier report\nHead: {HEAD}\nVERDICT: 0 blocker\nSATISFIED: no\n\n"
            f"<details><summary>Details</summary>\n\n"
            f"Head: {HEAD}\nSATISFIED: no\nVerifier: codex/sol-6.1/high, pass 1\n\n</details>\n"
        ),
    }
    _mock_pr_api(
        monkeypatch,
        [_codex_review("no", "2026-12-27T01:01:00Z", pass_num=2)],
        [_comment("2026-12-27T01:05:00Z"), folded_v1],
    )
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)

    # undated negative review beside a dated one fails closed
    _mock_pr_api(
        monkeypatch,
        [
            _codex_review("no", "2026-12-27T01:00:00Z", pass_num=1),
            _codex_review("no", None, pass_num=1),
        ],
        [_comment("2026-12-27T01:15:00Z")],
    )
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)


def test_cli_start_exercises_both_guards_together_5470(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """End-to-end CLI `start --role verifier --pr 7` runs BOTH `codex_pass_on_head` and `earlier_verifier_session`."""
    import json
    import subprocess

    brief = tmp_path / "brief.md"
    brief.write_text("review\n- Budget: 40 tool calls\n")
    role_md = tmp_path / "verifier.md"
    role_md.write_text("---\nrole: verifier\nphase: verify\nreviews: true\nlean: true\n---\n")

    def run_cli(
        sessions: list[dict], reviews: list[dict], comments: list[dict]
    ) -> tuple[int, base.Posting, str]:
        og = base.Posting()
        listing(og, *sessions)
        monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
        monkeypatch.setattr(omnigent_agent, "pr_head_sha", lambda ref: HEAD)
        monkeypatch.setattr(omnigent_agent, "_can_write", lambda login: login == "writer")
        _mock_pr_api(monkeypatch, reviews, comments)

        sub_answers = {
            "repos/{owner}/{repo}/pulls/7": json.dumps(
                {"head": {"sha": HEAD}, "user": {"login": "author"}}
            ),
            "repos/{owner}/{repo}/pulls/7/reviews": json.dumps(reviews),
            "repos/{owner}/{repo}/issues/7/comments": json.dumps(comments),
            "user": json.dumps({"login": "runner"}),
            ".headRefOid": f"{HEAD}\n",
            "HEAD": f"{HEAD}\n",
        }

        def fake_sub_run(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
            key = cmd[-1]
            if key in sub_answers:
                return subprocess.CompletedProcess(cmd, 0, sub_answers[key], "")
            if not kw.get("check"):
                return subprocess.CompletedProcess(cmd, 1, "", "")
            raise subprocess.CalledProcessError(1, cmd)

        monkeypatch.setattr(omnigent_agent.subprocess, "run", fake_sub_run)
        monkeypatch.chdir(tmp_path)
        rc = omnigent_agent.main(
            [
                "start",
                "codex",
                "t",
                str(brief),
                str(tmp_path / "report.md"),
                "--role",
                str(role_md),
                "--pr",
                "7",
            ]
        )
        out = capsys.readouterr()
        return rc, og, out.out + out.err

    archived_s1 = [earlier(archived=True, created_at="2026-12-27T00:55:00Z")]
    proof = [_comment("2026-12-27T01:05:00Z", body=f"Head: {HEAD}\nManual: verified on device.")]

    # 1. Allowed: archived SATISFIED: no + newly created head-stamped Manual: proof
    rc, og, err = run_cli(archived_s1, [_codex_review("no", "2026-12-27T01:00:00Z")], proof)
    assert rc == 0 and len(og.bodies) == 1, err

    # 2. Refused: earlier SATISFIED: yes followed by SATISFIED: no + proof (enforced by both guards)
    rc, og, err = run_cli(
        archived_s1,
        [
            _codex_review("yes", "2026-12-27T00:58:00Z", pass_num=1),
            _codex_review("no", "2026-12-27T01:00:00Z", pass_num=2),
        ],
        proof,
    )
    assert rc == 1 and not og.bodies and "pass 2" in err

    # 3. Refused: plain status comment with no evidence marker
    rc, og, _ = run_cli(
        archived_s1,
        [_codex_review("no", "2026-12-27T01:00:00Z")],
        [_comment("2026-12-27T01:05:00Z", body="Still waiting for the simulator.")],
    )
    assert rc == 1 and not og.bodies

    # 4. Refused: undated archived completed session
    rc, og, _ = run_cli(
        [earlier(archived=True)],
        [_codex_review("no", "2026-12-27T01:00:00Z")],
        proof,
    )
    assert rc == 1 and not og.bodies


def test_evidence_reverify_local_session_refuses_blank_reviews_empty_author_and_unknown_verdict_5470(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fresh(name: str) -> tuple[base.Posting, Path]:
        og = base.Posting()
        listing(og, earlier(archived=True, created_at="2026-12-27T00:55:00Z"))
        ws = tmp_path / name
        ws.mkdir(parents=True, exist_ok=True)
        return og, ws

    folded_no = {
        "user": {"login": "writer"},
        "created_at": "2026-12-27T01:00:00Z",
        "body": (
            f"## Verifier report\nHead: {HEAD}\nVERDICT: 0 blocker\nSATISFIED: no\n\n"
            f"<details><summary>Details</summary>\n\n"
            f"Head: {HEAD}\nSATISFIED: no\nVerifier: codex/sol-6.1/high, pass 1\n\n</details>\n"
        ),
    }
    writer_proof = _comment("2026-12-27T01:05:00Z", login="writer")

    # Blank reviews response with folded negative verdict in comments -> REFUSED
    og, ws = fresh("blank-reviews")
    _mock_pr_api(monkeypatch, "", [folded_no, writer_proof])
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
        begin(og, ws, HEAD, monkeypatch=monkeypatch)

    # Literal [] reviews response with folded negative verdict in comments -> ALLOWED
    og, ws = fresh("empty-reviews-allowed")
    _mock_pr_api(monkeypatch, "[]", [folded_no, writer_proof])
    assert begin(og, ws, HEAD, monkeypatch=monkeypatch)[0]

    # Empty pull.user.login with proof author having independent write permission -> REFUSED
    og, ws = fresh("empty-author-login")
    _mock_pr_api(
        monkeypatch,
        "[]",
        [folded_no, writer_proof],
        pull_obj={"head": {"sha": HEAD}, "user": {"login": ""}},
    )
    with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
        begin(og, ws, HEAD, monkeypatch=monkeypatch)

    # Dated review with absent or unknown SATISFIED: value + newer proof -> REFUSED
    absent = {
        "commit_id": HEAD,
        "submitted_at": "2026-12-27T01:00:00Z",
        "user": {"login": "writer"},
        "body": "Verifier (codex/terra-6.1/med), pass 1 on abc\nVERDICT: 0 blocker\n",
    }
    unknown = _codex_review("maybe", "2026-12-27T01:00:00Z", pass_num=1)
    for idx, bad_review in enumerate((absent, unknown)):
        og, ws = fresh(f"bad-satisfied-{idx}")
        _mock_pr_api(monkeypatch, [bad_review], [writer_proof])
        with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
            begin(og, ws, HEAD, monkeypatch=monkeypatch)

    # Partial/malformed pagination after a usable first page or non-JSON reviews -> REFUSED
    import json

    for idx, (bad_reviews, bad_comments) in enumerate(
        (
            ("not-json", [folded_no, writer_proof]),
            ("{}", [folded_no, writer_proof]),
            ("[]", json.dumps([folded_no, writer_proof]) + " not-json"),
            ("[]", json.dumps([folded_no, writer_proof]) + "{}"),
        )
    ):
        og, ws = fresh(f"bad-pagination-{idx}")
        _mock_pr_api(monkeypatch, bad_reviews, bad_comments)
        with pytest.raises(omnigent_agent.Fail, match=rf"{og.base}/c/first"):
            begin(og, ws, HEAD, monkeypatch=monkeypatch)
