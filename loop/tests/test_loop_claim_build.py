"""loop.py's claim() as building starts (#4287): a record on each issue with no active claim, an assignee only where
the issue has none, and the PR follows; a refused write is reported, and a refused record leaves the issue unassigned.
Moved with the claim from the gatekeeper's `check build` (#4679)."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest
from approvals_harness import approvals, approved, held, labelled, node, note, pull
from loop_claims import (  # noqa: F401  (fixtures; claim_harness is autouse)
    claim_harness,
    claims,
    session_fields,
)
from test_loop import loop


def test_building_records_the_claim_where_none_is_and_the_pr_follows(
    assigned: list[tuple[Any, ...]],
) -> None:
    """A record on each issue with no active claim, assigned or not (#4287); an assignee only where the issue has none."""
    free = held(approved(1), events=(labelled("ann"),))
    claimed = held(approved(2), "ann", events=(labelled("ann"),))
    assert loop.claim(pull(), [free, claimed]) == []
    assert assigned == [
        (1, "Assigned: @ann\nBy: loop\nPR: #7\n"),
        (1, "ann", True),
        (2, "Assigned: @ann\nBy: claim\nPreassigned: yes\nPR: #7\n"),
        (7, "ann", True),
    ]
    assigned.clear()
    recorded = {
        **claimed,
        "comments": {
            "nodes": [
                *claimed["comments"]["nodes"],
                note(approvals.fold("Assigned: @ann", details="By: loop\nPR: #7")),
            ]
        },
    }
    assert loop.claim(held(pull(), "ann"), [recorded]) == []
    assert assigned == []


def test_a_refused_assignment_is_reported_and_never_blocks(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(number: int, login: str, add: bool) -> None:
        raise subprocess.CalledProcessError(1, "gh", stderr="Validation Failed")

    monkeypatch.setattr(approvals, "assign", refuse)
    assert loop.claim(pull(), [held(approved(1), events=(labelled("ann"),))]) == [
        "#1: could not assign @ann (Validation Failed)"
    ]


def test_a_refused_record_leaves_the_issue_unassigned_and_says_so(
    monkeypatch: pytest.MonkeyPatch, assigned: list[tuple[Any, ...]]
) -> None:
    def refuse(number: int, body: str) -> None:
        raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 403: issue is locked")

    monkeypatch.setattr(approvals, "comment", refuse)
    assert loop.claim(pull(), [held(approved(1), events=(labelled("ann"),))]) == [
        "#1: did not assign @ann: could not record the claim (HTTP 403: issue is locked)"
    ]
    assert assigned == []  # no assignment release would read as a person's


def test_the_assignment_record_reads_folded() -> None:
    issue = node(
        comments=(approvals.fold(f"{loop.ASSIGNED}ann", details="By: loop\nPR: #7"),),
        timelineItems={
            "nodes": [
                {
                    "__typename": "AssignedEvent",
                    "createdAt": "2026-01-02T00:00:00Z",
                    "assignee": {"login": "ann"},
                }
            ]
        },
    )
    assert loop.assigned_by_loop(issue, "ann")
