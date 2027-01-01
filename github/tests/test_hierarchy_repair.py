"""Unit tests for hierarchy_repair.py and hierarchy-repair.yml (#5777)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "github-tracker" / "scripts"
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location("hierarchy_repair", SCRIPTS / "hierarchy_repair.py")
assert SPEC and SPEC.loader
hr = importlib.util.module_from_spec(SPEC)
sys.modules["hierarchy_repair"] = hr
SPEC.loader.exec_module(hr)


class FakeTracker:
    def __init__(self, issues: dict[int, dict[str, Any]]) -> None:
        self.issues = {k: dict(v) for k, v in issues.items()}
        self.links: list[tuple[int, int]] = []
        self.created_inboxes: list[dict[str, Any]] = []
        self._next_number = max(self.issues, default=100) + 1

    def get_issue(self, number: int) -> dict[str, Any] | None:
        return self.issues.get(number)

    def list_inbox_issues(self, label: str) -> list[dict[str, Any]]:
        low = label.lower()
        return [
            item
            for item in self.issues.values()
            if str(item.get("state") or "").upper() == "OPEN"
            and not item.get("is_pr")
            and low in {lbl.lower() for lbl in item.get("labels") or ()}
        ]

    def link_sub_issue(self, parent_number: int, child_id: int) -> None:
        self.links.append((parent_number, child_id))

    def create_inbox_issue(self, title: str, body: str, label: str) -> dict[str, Any]:
        num = self._next_number
        self._next_number += 1
        created = {
            "id": num * 1000,
            "number": num,
            "state": "OPEN",
            "is_pr": False,
            "title": title,
            "body": body,
            "labels": [label],
            "issue_type": None,
            "parent_number": None,
            "sub_issues_total": 0,
        }
        self.issues[num] = created
        self.created_inboxes.append(created)
        return created


def _issue(
    number: int,
    *,
    body: str = "",
    state: str = "OPEN",
    labels: list[str] | None = None,
    issue_type: str | None = None,
    parent_number: int | None = None,
    sub_issues_total: int = 0,
    is_pr: bool = False,
) -> dict[str, Any]:
    return {
        "id": number * 100,
        "number": number,
        "state": state,
        "is_pr": is_pr,
        "body": body,
        "labels": labels or [],
        "issue_type": issue_type,
        "parent_number": parent_number,
        "sub_issues_total": sub_issues_total,
    }


DEFAULT_SETTINGS = {
    "triage_inbox": [],
    "triage_inbox_label": "triage:inbox",
    "sub_issue_rollover_at": 90,
}


def test_existing_parent_is_left_untouched() -> None:
    client = FakeTracker({10: _issue(10, body="Part of #99", parent_number=42)})
    res = hr.repair_issue(10, client, DEFAULT_SETTINGS)
    assert res.action == "already_parented"
    assert res.parent == 42
    assert client.links == []
    assert client.created_inboxes == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"labels": ["kind:goal"]},
        {"labels": ["kind:promise"]},
        {"labels": ["triage:inbox"]},
        {"issue_type": "Goal"},
        {"issue_type": "Promise"},
    ],
)
def test_root_issues_are_skipped(kwargs: dict[str, Any]) -> None:
    client = FakeTracker({10: _issue(10, **kwargs)})
    res = hr.repair_issue(10, client, DEFAULT_SETTINGS)
    assert res.action == "skipped_root"
    assert client.links == []


def test_part_of_links_natively_to_open_parent() -> None:
    client = FakeTracker(
        {
            42: _issue(42, labels=["epic"], sub_issues_total=12),
            100: _issue(100, body="Some context.\n\nPart of #42\n"),
        }
    )
    res = hr.repair_issue(100, client, DEFAULT_SETTINGS)
    assert res.action == "linked_part_of"
    assert res.parent == 42
    assert client.links == [(42, 10000)]


def test_part_of_in_code_fence_or_closed_parent_falls_back_to_inbox() -> None:
    client = FakeTracker(
        {
            1: _issue(1, labels=["triage:inbox"], sub_issues_total=5),
            42: _issue(42, state="CLOSED", sub_issues_total=2),
            100: _issue(100, body="```\nPart of #999\n```\nPart of #42"),
        }
    )
    res = hr.repair_issue(100, client, DEFAULT_SETTINGS)
    assert res.action == "linked_inbox"
    assert res.parent == 1
    assert client.links == [(1, 10000)]


def test_unparented_issue_links_to_active_triage_inbox() -> None:
    client = FakeTracker(
        {
            5: _issue(5, labels=["triage:inbox"], sub_issues_total=20),
            101: _issue(101, body="Opened from web form with no parent."),
        }
    )
    res = hr.repair_issue(101, client, DEFAULT_SETTINGS)
    assert res.action == "linked_inbox"
    assert res.parent == 5
    assert res.rolled_over is False
    assert client.links == [(5, 10100)]


def test_triage_inbox_rolls_over_before_100_total_sub_issues() -> None:
    # Existing inbox has 90 total sub-issues (open + closed) -> must roll over to a new container
    client = FakeTracker(
        {
            5: _issue(5, labels=["triage:inbox"], sub_issues_total=90),
            102: _issue(102, body="New unparented issue."),
        }
    )
    res = hr.repair_issue(102, client, DEFAULT_SETTINGS)
    assert res.action == "linked_inbox_rollover"
    assert res.rolled_over is True
    assert len(client.created_inboxes) == 1
    new_inbox = client.created_inboxes[0]["number"]
    assert res.parent == new_inbox
    assert client.links == [(new_inbox, 10200)]


def test_dry_run_makes_no_writes_on_rollover_or_link() -> None:
    client = FakeTracker(
        {
            5: _issue(5, labels=["triage:inbox"], sub_issues_total=95),
            103: _issue(103, body="No parent"),
        }
    )
    res = hr.repair_issue(103, client, DEFAULT_SETTINGS, dry_run=True)
    assert res.action == "linked_inbox_rollover"
    assert res.rolled_over is True
    assert client.links == []
    assert client.created_inboxes == []


def test_workflow_and_pack_template_trigger_on_issue_open() -> None:
    for rel in (
        ".github/workflows/hierarchy-repair.yml",
        "github/skills/github-tracker/hierarchy-repair.yml",
    ):
        data = yaml.safe_load((REPO_ROOT / rel).read_text(encoding="utf-8"))
        # PyYAML 1.1 reads `on` as True
        triggers = data.get("on") or data.get(True)
        assert triggers["issues"]["types"] == ["opened"]
        assert data["permissions"]["issues"] == "write"
