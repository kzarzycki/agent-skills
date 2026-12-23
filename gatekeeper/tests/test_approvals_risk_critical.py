"""gatekeeper.py: a `risk:critical` label rates a PR critical, as `risk:high` rates it high, and flag() never removes it
(#4674)."""

from __future__ import annotations

import sys
import types
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from approvals_harness import approvals, issue, pull, writers  # noqa: F401
from test_approvals import MERGED_HIGH
from test_approvals_bot_verifier import (  # noqa: F401
    _no_forge,
    lane,
    renovate,
    verdict,
)
from test_approvals_row_spec import POLICY as ROW_POLICY
from test_approvals_row_spec import child, story
from test_approvals_spec_paths import SCOPED, owners, tooling


def test_risk_critical_label_rates_critical_and_asks_an_approval() -> None:
    pr = pull(labels=("risk:critical",))
    rated = approvals.rating(pr, [], None)
    assert (rated.level, rated.merge) == ("critical", "approval")
    assert "`risk:critical` is on PR #7" in rated.why


def test_risk_critical_label_on_a_named_issue_rates_the_pr_critical() -> None:
    rated = approvals.rating(pull(), [issue(3, "risk:critical")], None)
    assert (rated.level, rated.merge) == ("critical", "approval")
    assert "`risk:critical` is on #3" in rated.why


def test_risk_critical_label_outranks_risk_high_and_flag_leaves_it_on(
    monkeypatch: pytest.MonkeyPatch, added: list[tuple[int, str, bool]]
) -> None:
    monkeypatch.setattr(approvals, "board_risk", lambda _n: (None, ""))
    monkeypatch.setattr(approvals, "comment", lambda *_a: None)
    pr = pull(labels=("risk:critical", "risk:high", "risk:low"))
    assert approvals.rating(pr, [], None).level == "critical"
    approvals.flag(pr, [], None)
    assert not any(name == "risk:critical" and not add for _, name, add in added)
    # a PR with only the critical label gets no risk:high beside it
    added.clear()
    approvals.flag(pull(labels=("risk:critical",)), [], None)
    assert added == []


def test_raising_risk_high_beside_a_critical_label_takes_it_off_no_label(
    monkeypatch: pytest.MonkeyPatch, added: list[tuple[int, str, bool]]
) -> None:
    monkeypatch.setattr(approvals, "comment", lambda *_a: None)
    approvals.raise_risk(pull(labels=("risk:critical", "risk:low")), "a reason", None)
    assert (7, "risk:low", False) in added
    assert not any(name == "risk:critical" for _, name, _ in added)


def test_risk_critical_bot_label_rates_critical_and_needs_an_approval_in_a_required_lane() -> None:
    """A bump bot's major-version PR, labelled `risk:critical`, still has its verdict but waits for an approval."""
    loop = lane("required")
    pr = renovate(labels=["risk:critical"], reviews=(verdict(),))
    rated = approvals.rating(pr, [], loop)
    assert (rated.level, rated.merge) == ("critical", "approval")
    plain = renovate(reviews=(verdict(),))
    assert approvals.rating(plain, [], loop).level == "low"


def test_a_reverted_risk_critical_pr_makes_its_revert_high_risk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pull(labels=("risk:critical",)))
    assert approvals.reverted(7) == "`risk:critical` is on #7, which it reverts"


def test_a_merged_risk_critical_pr_makes_its_feature_branchs_merge_high(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """flag() adds no `risk:high` beside `risk:critical`, so merged_high must read both labels."""
    asked: list[str] = []
    forge = types.SimpleNamespace(
        merged_labelled=lambda _branch, name: (
            asked.append(name) or ([12] if name == "risk:critical" else [15])
        )
    )
    monkeypatch.setattr(approvals, "port", lambda _name: forge)
    assert MERGED_HIGH("feature", ["risk:high", "risk:critical"]) == [12, 15]
    assert asked == ["risk:high", "risk:critical"]


def test_a_row_whose_pr_carries_risk_critical_is_the_owners(writers: list[str]) -> None:
    pr = pull(files=("app.py",), labels=("risk:critical",))
    (line, *_rest) = approvals.proofs("build", pr, [child(parent=story())], ROW_POLICY)
    assert line.endswith(f"since `risk:critical` is on PR #{pr['number']}")


def test_a_spec_paths_issue_with_risk_critical_is_the_owners(writers: list[str]) -> None:
    pr = pull(files=("docs/agents/loop.md",))
    assert approvals.proofs("build", pr, [tooling("risk:critical")], SCOPED) == owners(
        "`risk:critical` is on #1"
    )


def test_risk_critical_sets_the_boards_risk_field_to_high(board_risks: dict[str, Any]) -> None:
    approvals.boarded(pull(labels=("risk:critical",)), None, approvals.board_risk(7))
    assert board_risks["set"] and "High" in str(board_risks["set"])
