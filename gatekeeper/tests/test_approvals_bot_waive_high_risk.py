"""gatekeeper.py: under `spec.auto: true` a `high` level is {spec: approval, merge: gates}, the owner's spec approval
standing in for the go; a `bot.<login>` lane with `waive: [issue]` names no spec, so a high-risk PR in it waits for
the owner's go on its head instead of passing `check merge` on the gates alone (#4434)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "gatekeeper" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_approvals import risk_rows
from test_approvals_bot_waive import _bot_pr

import gatekeeper as approvals

LANE = "bot_lanes:\n  renovate[bot]:\n    paths:\n      - uv.lock\n      - pyproject.toml\n"


def _policy(waive: str | None, extra: str = "") -> approvals.Policy:
    lane = LANE + (f"    waive: {waive}\n" if waive else "")
    return approvals.Policy("spec:\n  auto: true\n" + lane + extra)


ASKS_SPEC = "spec: approval, merge: gates"  # what `spec.auto: true` made of `high` before the table
RISK_LABELS = risk_rows(high_when="labels: [size:L]", high=ASKS_SPEC)
RISK_PATHS = risk_rows(high_when="paths: [pyproject.toml]", high=ASKS_SPEC)
PLAIN_LABELS = risk_rows(high_when="labels: [size:L]")


@pytest.fixture(autouse=True)
def _no_forge(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approvals, "moved_files", lambda _pull: [])
    monkeypatch.setattr(approvals, "pin_target", lambda _pull: None)
    monkeypatch.setattr(approvals, "merged_high", lambda _branch, _tags: [])
    monkeypatch.setattr(approvals, "go_on", lambda _pull, _head, _loop: None)


def _high(rule: str) -> dict[str, Any]:
    return (
        _bot_pr("uv.lock", labels=["size:L"]) if rule == RISK_LABELS else _bot_pr("pyproject.toml")
    )


@pytest.mark.parametrize("rule", [RISK_LABELS, RISK_PATHS], ids=["risk-labels", "risk-paths"])
def test_a_high_risk_bot_pr_waiving_its_issue_waits_for_the_owners_go(
    monkeypatch: pytest.MonkeyPatch, rule: str
) -> None:
    """The waiver passes the body checks, but the rating asks `go`, so the merge waits until an approver's go is on
    the head, and then passes."""
    loop = _policy("[issue, evidence]", rule)
    pr = _high(rule)
    assert approvals.bot_waives(pr, loop) == {"issue", "evidence"}
    found, issues = approvals.gated("merge", pr, None, loop)
    assert (found, issues) == ([], [])

    rated = approvals.rating(pr, issues, loop)
    assert (rated.level, rated.merge) == ("high", "go")
    assert rated.because.endswith(
        "its bot lane waives `issue`, so no approved spec stood in for the go"
    )
    waiting = approvals.go_waits(pr, issues, loop)
    assert len(waiting) == 1
    assert waiting[0].startswith(
        "PR #12 waits for an approver's go on its head (`approve merge 12 --head abc1234`"
    )

    monkeypatch.setattr(
        approvals, "go_on", lambda _pull, head, _loop: "owner" if head == "abc1234" else None
    )
    assert approvals.go_waits(pr, issues, loop) == []


def test_check_merge_waits_with_no_go_and_passes_with_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """`check merge`'s lines (proofs, then waits): the go alone holds the high-risk waived bot PR, and the go on the
    head clears it; a go on another head does not."""
    loop = _policy("[issue, evidence]", RISK_LABELS)
    pr = _high(RISK_LABELS)
    lines = approvals.proofs("merge", pr, [], loop) + approvals.waits(pr, [], loop, checks=[])
    assert len(lines) == 1 and "approve merge 12 --head abc1234" in lines[0]
    monkeypatch.setattr(
        approvals, "go_on", lambda _pull, head, _loop: "owner" if head == "old5678" else None
    )
    assert approvals.waits(pr, [], loop, checks=[]) == lines
    monkeypatch.setattr(
        approvals, "go_on", lambda _pull, head, _loop: "owner" if head == "abc1234" else None
    )
    assert approvals.proofs("merge", pr, [], loop) + approvals.waits(pr, [], loop, checks=[]) == []


def test_a_low_risk_waived_bot_pr_still_lands_on_the_gates() -> None:
    """Out of scope stays as it was: with no high term the waived lane's merge is the gates'."""
    loop = _policy("[issue, evidence]", RISK_PATHS)
    pr = _bot_pr("uv.lock")
    rated = approvals.rating(pr, [], loop)
    assert (rated.level, rated.merge) == ("low", "gates")
    assert approvals.go_waits(pr, [], loop) == []


def test_without_the_issue_waiver_the_rating_is_unchanged() -> None:
    """A bot lane that waives only `evidence` still needs an approved spec, which the risk rule holds for the owner,
    so the merge stays on the gates as before; outside `spec.auto: true` high asks a go already."""
    pr = _high(RISK_LABELS)
    for loop in (
        _policy("[evidence]", RISK_LABELS),
        _policy(None, RISK_LABELS),
    ):
        assert approvals.rating(pr, [], loop).merge == "gates"
    plain = approvals.Policy(LANE + "    waive: [issue, evidence]\n" + PLAIN_LABELS)
    rated = approvals.rating(pr, [], plain)
    assert rated.merge == "go" and "bot lane" not in rated.because
