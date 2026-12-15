"""`check session` leaves Mergify's merge-queue batch PR alone (#4390): the tracking rules are for an agent's PR, and a
batch PR that `mergify[bot]` opened from this repository's `mergify/merge-queue/` branch is no agent's. Any other
author or branch is still held to them."""

from __future__ import annotations

from typing import Any

import pytest
from approvals_harness import approvals, pull
from test_approvals import in_project

TRACKING = True  # the harness's `untracked` stub leaves this module the real rules
BRANCH = "mergify/merge-queue/0123abcd"


def batch(
    login: str = "mergify", kind: str = "Bot", branch: str = BRANCH, fork: bool = False
) -> dict[str, Any]:
    """A batch PR as the forge reads it: no `Impl:` line, no assignee, no closing issue."""
    pr = pull(body="Merge queue batch\n")
    pr.update(
        author={"login": login, "__typename": kind}, headRefName=branch, isCrossRepository=fork
    )
    pr["assignees"] = {"nodes": []}
    pr["closingIssuesReferences"]["nodes"] = []
    return pr


def session(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], pr: dict[str, Any]
) -> tuple[int, str]:
    in_project(monkeypatch)
    monkeypatch.setattr(approvals, "session_opted_in", lambda _loop: False)
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    code = approvals.main(["check", "session", "7"])
    return code, capsys.readouterr().out


def test_mergifys_batch_pr_passes_check_session(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = session(monkeypatch, capsys, batch())
    assert code == 0, out
    assert "has no `Impl:` line" not in out and "no assignee" not in out


@pytest.mark.parametrize(
    "pr",
    [
        pytest.param(batch(login="someone", kind="User"), id="a person on the batch branch"),
        pytest.param(batch(login="mergify", kind="User"), id="a person named mergify"),
        pytest.param(batch(login="renovate"), id="another bot"),
        pytest.param(batch(branch="feature/x"), id="mergify on another branch"),
        pytest.param(batch(fork=True), id="a fork's batch-named branch"),
    ],
)
def test_any_other_author_or_branch_is_still_tracked(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], pr: dict[str, Any]
) -> None:
    code, out = session(monkeypatch, capsys, pr)
    assert code == 1
    assert "has no `Impl:` line" in out and "has no assignee" in out


def test_queue_batch_fails_closed_on_fields_it_cannot_read() -> None:
    pr = batch()
    del pr["isCrossRepository"]
    assert not approvals.queue_batch(pr)
    assert approvals.queue_batch(batch())
