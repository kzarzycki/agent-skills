"""scripts/cloud_verifier.py: a Codex pass with no model or effort named passes none, and a second Codex
pass on a head that already has one is refused, naming it (#2870). `gh` and `codex` are the checkout fixture's stand-ins."""

from __future__ import annotations

import json

import pytest
from test_cloud_verifier import checkout, cv  # noqa: F401 - `checkout` is a fixture

_REAL_PASS_LOGINS = cv.pass_logins


@pytest.fixture(autouse=True)
def who_can_write(monkeypatch):
    """GitHub's answer: `writer` writes, `reader` is an org member who reads, and the PR's author and the runner are
    `author` and `runner`."""
    monkeypatch.setattr(cv, "can_write", lambda login: login == "writer")
    monkeypatch.setattr(cv, "pass_logins", lambda pr: {"author", "runner"})


REPORT = "# Report\n\nHead: x\nVERDICT: 0 blocker\nSATISFIED: yes\nRisk: low\n"


def test_a_codex_pass_with_no_model_or_effort_passes_none(checkout) -> None:  # noqa: F811
    _, _, brief, _, seen = checkout
    seen["report"] = REPORT
    assert cv.verify(7, brief, None, None) == 0
    assert "-m" not in seen["cmd"] and not any("model_reasoning_effort" in a for a in seen["cmd"])
    assert seen["brief"].startswith("AGENT_SIGNATURE=codex/?/?\n")


def test_a_start_that_names_sol_and_an_effort_keeps_them(checkout) -> None:  # noqa: F811
    _, _, brief, _, seen = checkout
    seen["report"] = REPORT
    assert cv.verify(7, brief, "gpt-6.1-sol", "high") == 0
    assert seen["cmd"][-5:] == ["-m", "gpt-6.1-sol", "-c", "model_reasoning_effort=high", "-"]


def test_a_second_codex_pass_on_an_unchanged_head_is_refused_naming_the_first(
    checkout,  # noqa: F811
    monkeypatch,
) -> None:
    _, head, brief, posted, seen = checkout
    seen["report"] = REPORT
    first = {
        "user": {"login": "writer"},
        "commit_id": head,
        "body": "Verifier (codex/terra-6.1/med), pass 1 on abc",
    }
    monkeypatch.setattr(cv, "pass_history", lambda pr: ([first], []))
    with pytest.raises(
        cv.Refused, match=r"already has a Codex verifier pass \(codex/terra-6.1/med, pass 1\)"
    ):
        cv.verify(7, brief, None, None)
    assert "cmd" not in seen and posted == []  # Codex never started


def test_a_pass_comment_of_this_script_counts_and_another_head_or_family_does_not(checkout) -> None:  # noqa: F811
    head = checkout[1]
    comment = {
        "user": {"login": "writer"},
        "body": f"Head: {head}\nVERDICT: 0 blocker\n\nVerifier: codex/sol-6.1/high, pass 2\n",
    }
    assert cv.earlier_codex_pass([], [comment], head) == ("codex/sol-6.1/high", "2")
    assert cv.earlier_codex_pass([], [comment], "f" * 40) is None  # a new head: a fix was pushed
    other = {"commit_id": head, "body": "Verifier (claude, same-family), pass 1"}
    assert cv.earlier_codex_pass([other], [], head) is None  # another route's pass is no Codex pass


def test_paginated_pages_are_read_back_to_back_and_a_bad_answer_is_none() -> None:
    pages = json.dumps([{"a": "] ["}]) + json.dumps([{"b": 2}])
    assert cv.json_arrays(pages) == [{"a": "] ["}, {"b": 2}]
    assert cv.json_arrays("not json") == []


def test_a_thread_pass_on_an_unchanged_head_is_refused_before_a_thread_is_made(
    monkeypatch, tmp_path
) -> None:
    head = "a" * 40
    monkeypatch.setattr(cv, "host_token", lambda: "t")
    monkeypatch.setattr(cv, "quota", lambda token: "ok")
    monkeypatch.setattr(cv, "Rpc", lambda token: object())
    monkeypatch.setattr(
        cv,
        "run",
        lambda *cmd, **kw: cv.subprocess.CompletedProcess(cmd, 0, "abc o/r feat/pr\n", ""),
    )
    first = {
        "user": {"login": "writer"},
        "commit_id": "abc",
        "body": "Verifier (codex/terra-6.1/med), pass 1",
    }
    monkeypatch.setattr(cv, "pass_history", lambda pr: ([first], []))

    def no_thread(*args):
        raise AssertionError("a thread was started")

    monkeypatch.setattr(cv, "thread_start", no_thread)
    brief = tmp_path / "brief.md"
    brief.write_text("Review.\n- Budget: 40 tool calls\n")
    with pytest.raises(cv.Refused, match=r"codex/terra-6.1/med, pass 1"):
        cv.thread_verify(7, brief, None, None, None, "env")
    assert head  # a later head is another pass: see earlier_codex_pass's test


def test_a_codex_pass_takes_the_model_and_effort_the_loop_config_names(
    checkout,  # noqa: F811
    tmp_path,
    monkeypatch,
) -> None:
    _, _, brief, _, seen = checkout
    seen["report"] = REPORT
    home = tmp_path / "agents-home"
    (home / ".agents").mkdir(parents=True)
    (home / ".agents" / "loop.yml").write_text(
        "agents:\n  verifier:\n    model: m-x\n    effort: low\n"
    )
    monkeypatch.setenv("HOME", str(home))
    assert cv.command(["verify", "--pr", "7", "--brief", str(brief)]) == 0
    assert seen["cmd"][-5:] == ["-m", "m-x", "-c", "model_reasoning_effort=low", "-"]
    # a flag outranks the file
    assert cv.command(["verify", "--pr", "7", "--brief", str(brief), "--model", "m-y"]) == 0
    assert seen["cmd"][seen["cmd"].index("-m") + 1] == "m-y"


def by(login: str, body: str, head: str) -> dict:
    return {"user": {"login": login}, "commit_id": head, "body": body}


def test_a_review_quoting_a_verdict_or_an_untrusted_heading_does_not_refuse_a_pass_3003(
    checkout,  # noqa: F811
    monkeypatch,
) -> None:
    head = checkout[1]
    heading = "Verifier (codex/terra-6.1/med), pass 1"
    reviews = [
        by("author", f"Re the earlier run:\n\n{heading}\n", head),  # after other text
        by("author", f"> {heading}\n", head),  # a blockquote of one
        by("reader", heading, head),  # an org member who only reads
        by("stranger", heading, head),
    ]
    monkeypatch.setattr(cv, "pass_history", lambda pr: (reviews, []))
    cv.refuse_repeat_codex_pass(7, head)  # no refusal
    monkeypatch.setattr(cv, "pass_history", lambda pr: ([by("writer", heading, head)], []))
    with pytest.raises(cv.Refused, match=r"pass 1"):
        cv.refuse_repeat_codex_pass(7, head)


def test_the_report_this_script_posts_is_found_as_a_pass_3003(checkout) -> None:  # noqa: F811
    head = checkout[1]
    report = (
        f"Head: {head}\nVERDICT: 0 blocker\nSATISFIED: yes\nRisk: low\n\n"
        "Verifier: codex/terra-6.1/med, pass 1\n\nThe criteria...\n"
    )
    posted = {"user": {"login": "author"}, "body": cv.folded_report(report)}
    assert posted["body"].startswith("## Verifier report")
    assert cv.earlier_codex_pass([], [posted], head, {"author"}) == ("codex/terra-6.1/med", "1")
    chatter = {"user": {"login": "author"}, "body": f"As posted:\n\n{posted['body']}"}
    assert cv.earlier_codex_pass([], [chatter], head, {"author"}) is None


def test_the_guard_uses_the_shared_predicate_3003(checkout, monkeypatch) -> None:  # noqa: F811
    head = checkout[1]
    seen = []

    def shared(reviews, comments, head, logins=(), writer=None):
        seen.append(head)
        return ("codex/shared", "9")

    monkeypatch.setattr(cv.verifier_pass, "earlier_codex_pass", shared)
    monkeypatch.setattr(cv, "pass_history", lambda pr: ([], []))
    with pytest.raises(cv.Refused, match=r"codex/shared, pass 9"):
        cv.refuse_repeat_codex_pass(7, head)
    assert seen == [head]


def test_a_start_with_a_brief_that_has_no_budget_line_is_refused(checkout) -> None:  # noqa: F811
    """`verify` and `thread` both refuse a brief without `- Budget: N tool calls` before any run (#2989)."""
    _, _, brief, _, seen = checkout
    brief.write_text("Review.\n- Report: tmp/loop/pr7-v1.md\n")
    with pytest.raises(cv.Refused, match="Budget: N tool calls"):
        cv.verify(7, brief, None, None)
    assert "cmd" not in seen
    with pytest.raises(cv.Refused, match="Budget: N tool calls"):
        cv.thread_verify(7, brief, None, None, None, "env")


def test_pr_only_metadata_validation_blocks_blank_reviews_and_empty_author_5470(
    monkeypatch,
) -> None:
    """PR-only cloud_verifier guard refuses evidence-only re-verify when reviews is blank (vs literal [])
    or pull.user.login is empty even when the proof author has independent write permission (#5470)."""
    head = "a" * 40
    folded_no = {
        "user": {"login": "writer"},
        "created_at": "2026-12-27T01:00:00Z",
        "body": (
            f"## Verifier report\nHead: {head}\nVERDICT: 0 blocker\nSATISFIED: no\n\n"
            f"<details><summary>Details</summary>\n\n"
            f"Head: {head}\nSATISFIED: no\nVerifier: codex/sol-6.1/high, pass 1\n\n</details>\n"
        ),
    }
    proof = {
        "user": {"login": "writer"},
        "created_at": "2026-12-27T01:05:00Z",
        "body": "Manual: verified on device.",
    }
    monkeypatch.setattr(cv, "pass_logins", _REAL_PASS_LOGINS)

    def mock_gh(reviews_out: str, comments_out: str, author_login: str) -> None:
        answers = {
            "repos/{owner}/{repo}/pulls/7": json.dumps(
                {"head": {"sha": head}, "user": {"login": author_login}}
            ),
            "repos/{owner}/{repo}/pulls/7/reviews": reviews_out,
            "repos/{owner}/{repo}/issues/7/comments": comments_out,
            "user": json.dumps({"login": "runner"}),
        }

        def fake_run(*cmd, **kw):
            return cv.subprocess.CompletedProcess(cmd, 0, answers[cmd[-1]], "")

        monkeypatch.setattr(cv, "run", fake_run)

    # Blank reviews response with folded negative verdict in comments -> REFUSED
    mock_gh("", json.dumps([folded_no, proof]), "author")
    with pytest.raises(cv.Refused, match=r"codex/sol-6.1/high, pass 1"):
        cv.refuse_repeat_codex_pass(7, head)

    # Literal [] reviews response with folded negative verdict in comments -> ALLOWED
    mock_gh("[]", json.dumps([folded_no, proof]), "author")
    cv.refuse_repeat_codex_pass(7, head)

    # Empty pull.user.login with proof author having independent write permission -> REFUSED
    mock_gh("[]", json.dumps([folded_no, proof]), "")
    with pytest.raises(cv.Refused, match=r"codex/sol-6.1/high, pass 1"):
        cv.refuse_repeat_codex_pass(7, head)

    # Partial/malformed pagination after a usable first page or non-JSON reviews -> REFUSED
    for bad_reviews, bad_comments in (
        ("not-json", json.dumps([folded_no, proof])),
        ("{}", json.dumps([folded_no, proof])),
        ("[]", json.dumps([folded_no, proof]) + " not-json"),
        ("[]", json.dumps([folded_no, proof]) + "{}"),
    ):
        mock_gh(bad_reviews, bad_comments, "author")
        with pytest.raises(cv.Refused, match=r"codex/sol-6.1/high, pass 1"):
            cv.refuse_repeat_codex_pass(7, head)
