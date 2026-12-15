"""approvals.py: a `land` right after `record approval merge` merges on its first try where the base requires the
gate's own `loop:approvals` status, which the project's workflow left pending before the go (#4443)."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest
from approvals_harness import (
    approvals,
    hub,  # noqa: F401
    lands,  # noqa: F401
    status,
)


@pytest.fixture
def approvals_required(monkeypatch: pytest.MonkeyPatch) -> None:
    """The base's rules require `land` and the gate's own `loop:approvals`, as the project template's ruleset does."""
    monkeypatch.setattr(approvals, "required_checks", lambda _base: {"land", "loop:approvals"})


def github_refuses_a_pending_required_status(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """GitHub's merge refuses while a status the base requires is not `success` on the head, as its rulesets do."""
    fake = approvals.github.gh

    def gh(*args: str, data: str | None = None) -> str:
        if args[:2] == ("pr", "merge"):
            head = args[args.index("--match-head-commit") + 1]
            newest: dict[str, str] = {}
            for each in hub.get(head, []):  # newest first
                newest.setdefault(each["context"], each["state"])
            if (state := newest.get("loop:approvals")) != "success":
                raise subprocess.CalledProcessError(
                    1,
                    ("gh", *args),
                    "",
                    f'Required status check "loop:approvals" is {state or "expected"}.',
                )
        return fake(*args, data=data)

    monkeypatch.setattr(approvals.github, "gh", gh)


def test_land_right_after_a_go_is_not_held_by_its_own_pending_status(
    lands: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    approvals_required: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    head = lands["open"](7, {"7.txt": "7\n"})
    # the workflow ran `check merge` before the go and set the status from its exit 3; it has not run since
    hub[head] = [status("loop:approvals", "Waiting for the owner's go", state="pending")]
    assert approvals.main(["approve", "merge", "7", "--head", head]) == 0
    github_refuses_a_pending_required_status(lands, hub, monkeypatch)
    code, lines = lands["land"]("7", "--only")
    assert code == 0, lines
    assert lands["merged"]() == ["7"]
    newest = next(each for each in hub[head] if each["context"] == "loop:approvals")
    assert newest["state"] == "success"


def test_land_posts_no_own_status_the_base_does_not_require(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "required_checks", lambda _base: {"land"})
    head = lands["open"](7, {"7.txt": "7\n"})
    code, lines = lands["land"]("7")
    assert code == 0, lines
    assert lands["merged"]() == ["7"]
    assert not any(each["context"] == "loop:approvals" for each in hub.get(head, []))
