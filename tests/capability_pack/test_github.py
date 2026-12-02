from __future__ import annotations

import subprocess

import pytest

from tools.capability_pack.github import GitHubError, reconcile_draft_pr, reconcile_pr


def _completed(arguments, returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(arguments, returncode, stdout, stderr)


def test_draft_reconciliation_commits_pushes_and_returns_created_pr(tmp_path) -> None:
    calls = []

    def runner(arguments, repository):
        calls.append((arguments, repository))
        if arguments[:4] == ["git", "diff", "--cached", "--quiet"]:
            return _completed(arguments, 1)
        if arguments[:4] == ["gh", "pr", "list", "--state"]:
            return _completed(arguments, stdout="[]")
        if arguments[:3] == ["gh", "pr", "create"]:
            return _completed(arguments, stdout="https://github.test/pull/31\n")
        return _completed(arguments)

    number = reconcile_draft_pr(
        tmp_path,
        branch="automation/engineering-consumer-sync",
        title="adopt",
        body="body",
        commit_message="adopt",
        command_runner=runner,
    )
    assert number == 31
    commands = [arguments for arguments, _ in calls]
    assert ["git", "commit", "-m", "adopt"] in commands
    assert any(arguments[:2] == ["git", "push"] for arguments in commands)
    assert any(arguments[:3] == ["gh", "pr", "create"] for arguments in commands)


def test_pr_failure_after_branch_write_fails_closed(tmp_path) -> None:
    def runner(arguments, _repository):
        if arguments[:4] == ["git", "diff", "--cached", "--quiet"]:
            return _completed(arguments, 0)
        if arguments[:4] == ["gh", "pr", "list", "--state"]:
            return _completed(arguments, stdout="[]")
        if arguments[:3] == ["gh", "pr", "create"]:
            return _completed(arguments, 1, stderr="API offline")
        return _completed(arguments)

    with pytest.raises(GitHubError, match="branch_written_pr_failed: API offline"):
        reconcile_draft_pr(
            tmp_path,
            branch="automation/engineering-consumer-sync",
            title="adopt",
            body="body",
            commit_message="adopt",
            command_runner=runner,
        )


def test_existing_pr_is_updated_and_returned_to_draft_without_new_commit(tmp_path) -> None:
    calls = []

    def runner(arguments, _repository):
        calls.append(arguments)
        if arguments[:4] == ["git", "diff", "--cached", "--quiet"]:
            return _completed(arguments, 0)
        if arguments[:4] == ["gh", "pr", "list", "--state"]:
            return _completed(arguments, stdout='[{"number":44,"isDraft":false}]')
        return _completed(arguments)

    number = reconcile_draft_pr(
        tmp_path,
        branch="automation/engineering-consumer-sync",
        title="adopt",
        body="body",
        commit_message="adopt",
        command_runner=runner,
    )
    assert number == 44
    assert not any(arguments[:2] == ["git", "commit"] for arguments in calls)
    assert ["gh", "pr", "edit", "44", "--title", "adopt", "--body", "body"] in calls
    assert ["gh", "pr", "ready", "--undo", "44"] in calls


BUMP = "claude/ready-pack-bump-engineering-v0.37.0"


def _ready_runner(calls, *, existing="[]", others="[]", close_fails=()):
    def runner(arguments, _repository):
        calls.append(arguments)
        if arguments[:4] == ["git", "diff", "--cached", "--quiet"]:
            return _completed(arguments, 1)
        if arguments[:4] == ["gh", "pr", "list", "--state"] and "--head" in arguments:
            return _completed(arguments, stdout=existing)
        if arguments[:4] == ["gh", "pr", "list", "--state"]:
            return _completed(arguments, stdout=others)
        if arguments[:3] == ["gh", "pr", "create"]:
            return _completed(arguments, stdout="https://github.test/pull/60\n")
        if arguments[:3] == ["gh", "pr", "close"] and arguments[3] in close_fails:
            return _completed(arguments, 1, stderr="boom")
        return _completed(arguments)

    return runner


def _bump(tmp_path, runner, **options):
    return reconcile_pr(
        tmp_path,
        branch=BUMP,
        title="chore: adopt engineering-v0.37.0",
        body="body",
        commit_message="chore: adopt engineering-v0.37.0",
        command_runner=runner,
        **options,
    )


def test_ready_reconciliation_opens_a_non_draft_pr_on_the_base(tmp_path) -> None:
    calls: list = []
    assert _bump(tmp_path, _ready_runner(calls), base="trunk") == 60
    create = next(arguments for arguments in calls if arguments[:3] == ["gh", "pr", "create"])
    assert "--draft" not in create
    assert create[create.index("--base") + 1] == "trunk"
    assert create[create.index("--head") + 1] == BUMP


def test_ready_reconciliation_leaves_a_ready_pr_ready_and_marks_a_draft_ready(tmp_path) -> None:
    calls: list = []
    runner = _ready_runner(calls, existing='[{"number":44,"isDraft":false}]')
    assert _bump(tmp_path, runner) == 44
    assert ["gh", "pr", "ready", "--undo", "44"] not in calls
    assert ["gh", "pr", "ready", "44"] not in calls
    calls.clear()
    runner = _ready_runner(calls, existing='[{"number":45,"isDraft":true}]')
    assert _bump(tmp_path, runner) == 45
    assert ["gh", "pr", "ready", "45"] in calls
    assert not any(arguments[:3] == ["gh", "pr", "create"] for arguments in calls)


def test_the_deprecated_draft_alias_still_opens_a_draft(tmp_path) -> None:
    calls: list = []
    runner = _ready_runner(calls)
    reconcile_draft_pr(
        tmp_path, branch=BUMP, title="t", body="b", commit_message="m", command_runner=runner
    )
    create = next(arguments for arguments in calls if arguments[:3] == ["gh", "pr", "create"])
    assert "--draft" in create


def test_older_bump_prs_are_closed_as_superseded_and_others_left_alone(tmp_path) -> None:
    calls: list = []
    others = (
        '[{"number":60,"headRefName":"claude/ready-pack-bump-engineering-v0.37.0"},'
        '{"number":51,"headRefName":"claude/ready-pack-bump-engineering-v0.36.9"},'
        '{"number":52,"headRefName":"claude/ready-pack-bump-engineering-v0.36.8-next"},'
        '{"number":7,"headRefName":"claude/ready-feature"}]'
    )
    runner = _ready_runner(calls, others=others)
    assert _bump(tmp_path, runner, supersede_prefix="claude/ready-pack-bump-") == 60
    closed = [arguments for arguments in calls if arguments[:3] == ["gh", "pr", "close"]]
    assert closed == [
        ["gh", "pr", "close", "51", "--comment", "superseded by #60", "--delete-branch"],
        ["gh", "pr", "close", "52", "--comment", "superseded by #60", "--delete-branch"],
    ]
    pushed = next(i for i, arguments in enumerate(calls) if arguments[:2] == ["git", "push"])
    assert pushed < calls.index(closed[0])  # the new PR stands before any older one closes


def test_a_pr_that_cannot_be_closed_does_not_fail_the_run(tmp_path, capsys) -> None:
    calls: list = []
    others = '[{"number":51,"headRefName":"claude/ready-pack-bump-a"},{"number":52,"headRefName":"claude/ready-pack-bump-b"}]'
    runner = _ready_runner(calls, others=others, close_fails=("51",))
    assert _bump(tmp_path, runner, supersede_prefix="claude/ready-pack-bump-") == 60
    assert "could not close #51" in capsys.readouterr().err
    assert ["gh", "pr", "close", "52", "--comment", "superseded by #60", "--delete-branch"] in calls


def test_nothing_is_closed_without_a_supersede_prefix(tmp_path) -> None:
    calls: list = []
    _bump(tmp_path, _ready_runner(calls))
    assert not any(arguments[:3] == ["gh", "pr", "close"] for arguments in calls)
