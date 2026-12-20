"""A PR made under a session carries the session's link (#2825): `loop.py claim <issue>` writes it on the issue before
any PR exists (lead.md step 1 runs it: tests/test_loop_rule_registry.py, claim-issue). Where `check session` and
`check merge` once failed an `Impl:` line that lacked it, nothing gates on the line since #4679."""

from __future__ import annotations

import pytest
from approvals_harness import approvals, approved
from loop_claims import (  # noqa: F401  (fixtures; claim_harness is autouse)
    claim_harness,
    claims,
    session_fields,
)
from test_approvals import TRACKER, in_project, loop_md
from test_loop import loop

SERVER, LEAD = "https://example.test", "0123456789abcdef0123456789abcdef"
LINK = f"{SERVER}/c/{LEAD}"
LOOP = loop_md("verifier:\n  same_family: high\n")  # its verdict is from the author's own family


def test_claim_on_an_issue_with_no_pr_writes_the_assigned_record_with_the_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Acceptance 1: no PR is read, and the issue gets its claim and a Session line."""
    in_project(monkeypatch)
    monkeypatch.setenv("OMNIGENT_SESSION_LINK", LINK)
    monkeypatch.setattr(approvals, "project", lambda: (TRACKER, LOOP))
    monkeypatch.setattr(approvals, "viewer", lambda: "owner")
    monkeypatch.setattr(approvals, "issue_node", lambda _n: approved(1, "area:web", "kind:bug"))
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pytest.fail("read a PR"))
    posted: list[str] = []
    monkeypatch.setattr(approvals, "comment", lambda _n, body: posted.append(body))
    assert loop.main(["claim", "1"]) == 0
    assert [approvals.machine(body) for body in posted] == [
        f"Assigned: @owner\nBy: claim\nSession: {LINK}\n"
    ]
