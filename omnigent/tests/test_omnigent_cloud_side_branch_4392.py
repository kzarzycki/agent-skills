"""#4392: a cloud worker pushes only to `claude/*`, so on a PR whose head is `loop/…` or `fix/…` its fix round lands on a
side branch and the PR's head never moves. `wait --pr` says so loudly when it collects the report: the side branch, its
tip, the head still where it was, and the fast-forward (or the merge, where they diverged)."""

import json
from pathlib import Path

import pytest
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    FakeOmnigent,
    no_model,
    no_sleep,
    omnigent_agent,
    on_pr,
    this_repo,
    trusted_folders,
)

HEAD, TIP = "1" * 40, "2" * 40


def fake_forge(
    monkeypatch: pytest.MonkeyPatch,
    head_ref: str = "loop/12-fix",
    head_sha: str = HEAD,
    tip: str | None = TIP,
    status: str = "ahead",
    report: str = "Branch: claude/x\n",
) -> list[tuple[str, ...]]:
    """``gh`` for PR 7 of ``o/r``: its head ``head_ref`` at ``head_sha``, the side branch ``claude/x`` at ``tip``
    (None: not on the forge), their compare ``status``, and the worker's report comment 9. Returns the calls."""
    calls: list[tuple[str, ...]] = []

    def gh(*args: str) -> str:
        calls.append(args)
        if args[:2] == ("repo", "view"):
            return "o/r\n"
        path = args[1]
        if path == "repos/o/r/issues/comments/9":
            return json.dumps(on_pr(7, report))
        if path == "repos/o/r/pulls/7":
            return json.dumps({"head": {"ref": head_ref, "sha": head_sha}})
        if path == "repos/o/r/branches/claude/x":
            if tip is None:
                raise omnigent_agent.Fail(
                    "gh api repos/o/r/branches/claude/x: Branch not found (HTTP 404)"
                )
            return json.dumps({"commit": {"sha": tip}})
        if path.startswith("repos/o/r/compare/"):
            assert path == f"repos/o/r/compare/{head_sha}...{tip}"
            return json.dumps({"status": status})
        raise AssertionError(args)

    monkeypatch.setattr(omnigent_agent, "gh", gh)
    return calls


def side(info: dict | None = None) -> str:
    return omnigent_agent.side_branch(
        {"git_branch": "claude/x"} if info is None else info, 7, "o/r"
    )


def test_a_side_branch_ahead_of_a_non_claude_head_is_said_with_its_fast_forward(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_forge(monkeypatch)
    line = side()
    assert line.startswith("WARNING:") and "claude/x at 222222222222" in line
    assert "head branch is loop/12-fix, still at 111111111111" in line and "did not move" in line
    assert f"`gh api -X PATCH repos/o/r/git/refs/heads/loop/12-fix -f sha={TIP}`" in line


def test_a_diverged_side_branch_is_said_with_the_merge_not_a_fast_forward(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_forge(monkeypatch, status="diverged")
    line = side()
    assert (
        "does not fast-forward (diverged)" in line
        and "merge origin/claude/x into loop/12-fix" in line
    )
    assert "PATCH" not in line


@pytest.mark.parametrize(
    ("kwargs", "info"),
    [
        ({"head_ref": "claude/x"}, None),  # the session pushed to the PR's own head
        ({"tip": HEAD}, None),  # the head already moved to the tip
        ({"status": "behind"}, None),  # the head holds the branch's commits (merged in)
        ({"status": "identical"}, None),
        ({"tip": None}, None),  # it pushed nothing
        ({}, {"git_branch": "loop/12-fix"}),  # not a cloud branch
        ({}, {}),  # the record names no branch
    ],
)
def test_nothing_is_said_when_the_pr_has_the_work_or_nothing_was_pushed(
    monkeypatch: pytest.MonkeyPatch, kwargs: dict, info: dict | None
) -> None:
    fake_forge(monkeypatch, **kwargs)
    assert side(info) == ""


def test_a_session_with_no_claude_branch_reads_nothing_from_the_forge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = fake_forge(monkeypatch)
    assert side({}) == "" and calls == []


def test_a_failed_read_is_said_never_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    def gh(*args: str) -> str:
        raise omnigent_agent.Fail("gh api repos/o/r/pulls/7: HTTP 502")

    monkeypatch.setattr(omnigent_agent, "gh", gh)
    line = side()
    assert "was not read" in line and "HTTP 502" in line


def test_wait_pr_says_the_side_branch_when_it_collects_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_forge(monkeypatch)
    og = FakeOmnigent(reply="https://github.com/o/r/pull/7#issuecomment-9")
    report = tmp_path / "r.md"
    sid, _ = omnigent_agent.start(og, "claude-cloud", "t", "do X", report, None, 0, pr=7)
    og.git_branches[sid] = "claude/x"
    assert omnigent_agent.wait(og, sid, report, pr=7) == str(report)
    assert report.read_text() == "Branch: claude/x\n"  # the report as posted, untouched
    warned = [line for line in capsys.readouterr().err.splitlines() if "did not move" in line]
    assert len(warned) == 1 and warned[0].startswith(f"session {sid}: WARNING:")


def test_wait_pr_on_a_claude_head_says_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_forge(monkeypatch, head_ref="claude/x")
    og = FakeOmnigent(reply="https://github.com/o/r/pull/7#issuecomment-9")
    report = tmp_path / "r.md"
    sid, _ = omnigent_agent.start(og, "claude-cloud", "t", "do X", report, None, 0, pr=7)
    og.git_branches[sid] = "claude/x"
    assert omnigent_agent.wait(og, sid, report, pr=7) == str(report)
    assert "did not move" not in capsys.readouterr().err
