"""`loop.py claim --pr` reads the PR's base's policy, as `check build <pr>` does (#4734): a PR into a branch whose
.gatekeeper.yml asks for a session (`loop.session_required: true`) is refused with no session link, though the
default branch's policy asks for none, and the default branch's policy is not read for it."""

from __future__ import annotations

from typing import Any

import pytest
from approvals_harness import approvals, approved, held, labelled, pull
from loop_claims import (  # noqa: F401  (fixtures; claim_harness is autouse)
    claim_harness,
    claims,
    session_fields,
)
from test_approvals import TRACKER, in_project, loop_md
from test_loop import loop

# the default branch's policy asks for no session; the `release` branch's asks for one
POLICIES = {"main": loop_md(), "release": loop_md("loop:\n  session_required: true\n")}


def run_claim_pr(
    monkeypatch: pytest.MonkeyPatch, base: str
) -> tuple[int, list[str], list[tuple[int, str]]]:
    """`claim --pr 7` for a PR into `base`, with no session link (session_fields clears every variable): its exit, the
    bases whose policy was read, and every comment it would have posted."""
    in_project(monkeypatch)
    read: list[str] = []

    def project(*, base: str | None = None) -> tuple[str | None, str]:
        found = base or approvals.POLICY_BASE.get() or "main"
        read.append(found)
        return TRACKER, POLICIES[found]

    monkeypatch.setattr(approvals, "project", project)
    pr = pull()
    pr["baseRefName"] = base
    issue: dict[str, Any] = held(approved(1, "area:web", "kind:bug"), events=(labelled("ann"),))
    pr["closingIssuesReferences"]["nodes"] = [issue]
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    posted: list[tuple[int, str]] = []
    monkeypatch.setattr(approvals, "comment", lambda number, body: posted.append((number, body)))
    monkeypatch.setattr(approvals, "assign", lambda *_a, **_k: None)
    return loop.main(["claim", "--pr", "7"]), read, posted


def test_claim_pr_into_a_branch_whose_policy_asks_for_a_session_is_refused_with_no_link(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, read, posted = run_claim_pr(monkeypatch, "release")
    assert code == 1 and "names no session" in capsys.readouterr().out
    assert posted == []
    assert set(read) == {"release"}  # the default branch's policy is never read for this PR


def test_claim_pr_into_the_default_branch_claims_with_no_link_under_its_policy(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, read, posted = run_claim_pr(monkeypatch, "main")
    assert code == 0, capsys.readouterr().out
    assert set(read) == {"main"}
    assert [number for number, body in posted if body.startswith("Assigned: ")] == [1]
