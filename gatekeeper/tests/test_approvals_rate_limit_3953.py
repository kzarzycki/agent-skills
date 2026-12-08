"""A viewer or writer read GitHub rate-limited is no answer, and the refusal built on it names the rate limit, not a
"can't write" or "the forge names none" it never established; it still refuses (#3953)."""

from __future__ import annotations

import subprocess

import github_adapter
from approvals_harness import approvals, by, pull, specced
from test_approvals import AUTO
from test_approvals_early_claim import LOOP, build

LIMITED = (
    "gh: API rate limit exceeded for user ID 1. (HTTP 403)\nGitHub rate limit, resets at 23:00 UTC"
)


def limited(*args: str, **_kw: object) -> str:
    raise subprocess.CalledProcessError(1, ["gh", *args], "", LIMITED)


def test_a_rate_limited_viewer_and_writer_read_keep_the_limit_until_an_answer(monkeypatch) -> None:
    monkeypatch.setattr(github_adapter, "viewer_login", {})
    monkeypatch.setattr(github_adapter, "throttled_reads", {})
    monkeypatch.setattr(github_adapter, "gh", limited)
    assert github_adapter.whoami() == (None, False)
    assert github_adapter.read_writer("worker") == (False, False)
    assert (
        github_adapter.throttle()
        == github_adapter.throttle("worker")
        == "GitHub rate limit, resets at 23:00 UTC"
    )
    monkeypatch.setattr(
        github_adapter, "gh", lambda *a, **k: "write\n" if "permission" in a[1] else "loop\n"
    )
    assert github_adapter.read_writer("worker") == (True, True) and github_adapter.whoami() == (
        "loop",
        True,
    )
    assert github_adapter.throttle() is None and github_adapter.throttle("worker") is None


def test_an_author_whose_permission_read_was_rate_limited_is_held_naming_the_limit(
    monkeypatch,
) -> None:
    monkeypatch.setattr(approvals, "writer", lambda login: False)
    monkeypatch.setattr(
        approvals,
        "throttle",
        lambda login=None: LIMITED.splitlines()[-1] if login == "worker" else None,
    )
    issues = [by("worker", specced(6, "kind:bug")), by("drive-by", specced(7, "kind:bug"))]
    assert approvals.holds(pull(), issues, AUTO) == [
        (
            "#6: its spec is the owner's to approve under `spec.auto: true`, since the forge could not say whether its"
            " author @worker can write to the repo: GitHub rate limit, resets at 23:00 UTC; it still awaits their approval"
        ),
        (
            "#7: its spec is the owner's to approve under `spec.auto: true`, since its author @drive-by can't write to the"
            " repo; it still awaits their approval"
        ),
    ]


def test_check_build_refuses_an_assigned_issue_naming_the_rate_limit_when_the_viewer_read_was_limited(
    monkeypatch, capsys
) -> None:
    monkeypatch.setattr(approvals, "throttle", lambda login=None: LIMITED.splitlines()[-1])
    real = approvals.main

    def unread(argv):  # build() names a viewer; the rate-limited read leaves none
        monkeypatch.setattr(approvals, "viewer", lambda: None)
        approvals.issue_node(1)["assignees"] = {"nodes": [{"login": "owner"}]}
        return real(argv)

    monkeypatch.setattr(approvals, "main", unread)
    assert build(monkeypatch, LOOP) == 1
    said = capsys.readouterr().out
    assert (
        "#1 is assigned to @owner, not to the account running the loop (the forge could not say: GitHub rate"
        " limit, resets at 23:00 UTC)"
        in said
        and "names none" not in said
    )
