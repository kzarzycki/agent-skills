"""Unit tests for hygiene_report.py and .gatekeeper.yml hygiene policy parsing (#5777, #5778)."""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from approvals_harness import approvals, gatekeeper_md

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "gatekeeper" / "scripts"
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location("hygiene_report", SCRIPTS / "hygiene_report.py")
assert SPEC and SPEC.loader
hr = importlib.util.module_from_spec(SPEC)
sys.modules["hygiene_report"] = hr
SPEC.loader.exec_module(hr)

NOW = datetime(2027, 1, 15, 12, 0, tzinfo=UTC)


def test_hygiene_policy_defaults_and_minimal_team_config() -> None:
    assert approvals.hygiene_settings(None) == approvals.HYGIENE_DEFAULTS
    policy = gatekeeper_md(
        "hygiene:\n"
        "  triage_inbox:\n"
        "    - '101'\n"
        "  sub_issue_warn_at: 50\n"
        "  stale_draft_days: 10\n"
        "  teams:\n"
        "    - name: core\n"
        "      max_open_prs: 25\n"
        "    - name: web\n"
        "      max_open_prs: 15\n"
    )
    parsed = approvals.hygiene_settings(policy)
    assert parsed["triage_inbox"] == ["101"]
    assert parsed["sub_issue_warn_at"] == 50
    assert parsed["stale_draft_days"] == 10
    assert parsed["stale_issue_days"] == 30
    assert parsed["teams"] == [
        {"name": "core", "max_open_prs": 25},
        {"name": "web", "max_open_prs": 15},
    ]


@pytest.mark.parametrize(
    "block,expected",
    [
        ("  stale_draft_days: 0\n", "hygiene.stale_draft_days"),
        ("  sub_issue_warn_at: 0\n", "hygiene.sub_issue_warn_at"),
        ("  teams:\n    - name: core\n      max_open_prs: 0\n", "max_open_prs"),
        (
            "  teams:\n    - name: core\n      max_open_prs: 5\n    - name: core\n      max_open_prs: 10\n",
            "twice",
        ),
    ],
)
def test_hygiene_policy_refuses_invalid_bounds_and_duplicate_teams(
    block: str, expected: str
) -> None:
    with pytest.raises(approvals.Refused, match=expected):
        approvals.settings(approvals.Policy(gatekeeper_md("hygiene:\n" + block)))


def test_nightly_report_covers_all_issue_and_pr_sections() -> None:
    issues = [
        # Active triage inbox container (root)
        {
            "number": 1,
            "title": "Triage Inbox #1",
            "body": "",
            "state": "OPEN",
            "updated_at": "2027-01-14T00:00:00Z",
            "labels": ["triage:inbox"],
            "parent_number": None,
            "sub_issues_total": 12,
            "sub_issues_completed": 10,
        },
        # Unparented regular issue
        {
            "number": 10,
            "title": "Orphaned task",
            "body": "Needs a parent.",
            "state": "OPEN",
            "updated_at": "2027-01-10T00:00:00Z",
            "labels": ["kind:enhancement"],
            "parent_number": None,
            "sub_issues_total": 0,
            "sub_issues_completed": 0,
        },
        # Item sitting in triage inbox
        {
            "number": 11,
            "title": "Unsorted inbox item",
            "body": "",
            "state": "OPEN",
            "updated_at": "2027-01-12T00:00:00Z",
            "labels": ["kind:bug"],
            "parent_number": 1,
            "sub_issues_total": 0,
            "sub_issues_completed": 0,
        },
        # Parent nearing 100 total sub-issues (15 open + 45 closed = 60 total >= 55)
        {
            "number": 20,
            "title": "Large epic nearing limit",
            "body": "",
            "state": "OPEN",
            "updated_at": "2027-01-14T00:00:00Z",
            "labels": ["epic"],
            "parent_number": 30,
            "sub_issues_total": 60,
            "sub_issues_completed": 45,
        },
        # Closed parent with an open child (#22)
        {
            "number": 21,
            "title": "Closed epic",
            "body": "",
            "state": "CLOSED",
            "updated_at": "2027-01-01T00:00:00Z",
            "labels": ["epic"],
            "parent_number": 30,
            "sub_issues_total": 2,
            "sub_issues_completed": 1,
        },
        {
            "number": 22,
            "title": "Still open child of closed epic",
            "body": "",
            "state": "OPEN",
            "updated_at": "2027-01-13T00:00:00Z",
            "labels": ["kind:bug"],
            "parent_number": 21,
            "sub_issues_total": 0,
            "sub_issues_completed": 0,
        },
        # Complete Goal (should NOT be flagged)
        {
            "number": 30,
            "title": "Complete Goal",
            "body": "Measure: p95 latency < 100ms\nEnd: Q2 2027",
            "state": "OPEN",
            "updated_at": "2027-01-10T00:00:00Z",
            "labels": ["kind:goal"],
            "parent_number": None,
            "sub_issues_total": 2,
            "sub_issues_completed": 1,
        },
        # Goal missing both measure and end
        {
            "number": 31,
            "title": "Vague Goal",
            "body": "Make things better.",
            "state": "OPEN",
            "updated_at": "2027-01-10T00:00:00Z",
            "labels": ["kind:goal"],
            "parent_number": None,
            "sub_issues_total": 0,
            "sub_issues_completed": 0,
        },
        # Standing Promise missing measurement
        {
            "number": 32,
            "title": "Zero-downtime Promise",
            "body": "Limit: 99.9% availability.",
            "state": "OPEN",
            "updated_at": "2027-01-10T00:00:00Z",
            "labels": ["kind:promise"],
            "parent_number": None,
            "sub_issues_total": 0,
            "sub_issues_completed": 0,
        },
        # Stale regular issue (45 days untouched -> propose close)
        {
            "number": 40,
            "title": "Old enhancement",
            "body": "Nice to have.",
            "state": "OPEN",
            "updated_at": "2026-12-01T00:00:00Z",
            "labels": ["kind:enhancement"],
            "parent_number": 20,
            "sub_issues_total": 0,
            "sub_issues_completed": 0,
        },
        # Stale security/data-loss/privacy bugs (MUST be unconditionally exempt)
        {
            "number": 41,
            "title": "Fix potential data loss on crash",
            "body": "",
            "state": "OPEN",
            "updated_at": "2026-11-01T00:00:00Z",
            "labels": ["kind:bug"],
            "parent_number": 20,
            "sub_issues_total": 0,
            "sub_issues_completed": 0,
        },
        {
            "number": 42,
            "title": "Audit token handling",
            "body": "",
            "state": "OPEN",
            "updated_at": "2026-11-01T00:00:00Z",
            "labels": ["kind:bug", "security"],
            "parent_number": 20,
            "sub_issues_total": 0,
            "sub_issues_completed": 0,
        },
    ]

    prs = [
        # Almost ready to merge (non-draft, green checks, mergeable, awaiting review)
        {
            "number": 201,
            "title": "Ready PR",
            "state": "OPEN",
            "is_draft": False,
            "updated_at": "2027-01-14T12:00:00Z",
            "mergeable": "MERGEABLE",
            "review_decision": "APPROVED",
            "checks_state": "SUCCESS",
            "head_ref": "claude/ready-201",
            "labels": ["area:core"],
        },
        # Blocked by failing checks + conflict
        {
            "number": 202,
            "title": "Conflicting PR",
            "state": "OPEN",
            "is_draft": False,
            "updated_at": "2027-01-13T12:00:00Z",
            "mergeable": "CONFLICTING",
            "review_decision": "",
            "checks_state": "FAILURE",
            "head_ref": "claude/ready-202",
            "labels": ["area:core"],
        },
        # Stale draft PR (20 days unmoved >= 14)
        {
            "number": 203,
            "title": "Stale draft",
            "state": "OPEN",
            "is_draft": True,
            "updated_at": "2026-12-26T12:00:00Z",
            "mergeable": "MERGEABLE",
            "review_decision": "",
            "checks_state": "PENDING",
            "head_ref": "claude/wip-203",
            "labels": ["area:core"],
        },
    ]

    cfg = approvals.HYGIENE_DEFAULTS | {
        "teams": [{"name": "core", "max_open_prs": 2}],
    }
    report = hr.analyze(issues, prs, cfg, now=NOW)

    assert [i["number"] for i in report.unparented_issues] == [10]
    assert [i["number"] for i in report.inbox_items] == [11]
    assert len(report.parents_near_limit) == 1
    assert report.parents_near_limit[0]["number"] == 20
    assert report.parents_near_limit[0]["total"] == 60
    assert report.parents_near_limit[0]["closed"] == 45
    assert report.closed_parents_with_open_children == [
        {"number": 21, "title": "Closed epic", "open_children": [22]}
    ]
    assert [(g.number, g.missing) for g in report.incomplete_goals] == [
        (31, ("measure", "end")),
        (32, ("measurement",)),
    ]
    # #41 (data loss) and #42 (security) are unconditionally exempt
    assert [i["number"] for i in report.stale_issues] == [40]

    # PR section (#5778)
    core = report.team_prs["core"]
    assert core["open_count"] == 3
    assert core["soft_limit"] == 2
    assert core["over_soft_limit"] is True
    # Closest to done comes first: #201 (ready) -> #202 (non-draft failing) -> #203 (draft)
    assert [p["number"] for p in core["closest_to_done"]] == [201, 202, 203]
    assert core["closest_to_done"][0]["blockers"] == ("ready to merge",)
    assert "failing checks" in core["closest_to_done"][1]["blockers"]
    assert "merge conflict" in core["closest_to_done"][1]["blockers"]
    assert [d["number"] for d in report.stale_drafts] == [203]

    md = hr.render_markdown(report)
    assert hr.REPORT_MARKER in md
    assert "60/100 total" in md
    assert "over soft limit" in md
    assert "keep linked issue and branch intact" in md


def test_5781_extension_points_and_5775_parent_helper() -> None:
    goal = {
        "number": 30,
        "title": "Goal",
        "body": "Measure: x\nEnd: y",
        "state": "OPEN",
        "updated_at": "2027-01-10T00:00:00Z",
        "labels": ["kind:goal"],
        "parent_number": None,
    }
    report = hr.analyze(
        [goal],
        [],
        approvals.HYGIENE_DEFAULTS,
        now=NOW,
        goal_evaluator=lambda item, kind: ("alice", "near-limit"),
        extra_sections=[("Goal measurement states (#5781)", ["- #30: near-limit (owner: alice)"])],
    )
    assert hr.MEASUREMENT_STATES == ("green", "near-limit", "red", "unknown")
    assert report.goal_governance[0].owner == "alice"
    assert report.goal_governance[0].measurement_state == "near-limit"
    md = hr.render_markdown(report)
    assert "Goal measurement states (#5781)" in md

    # #5775 helper for pr_lint.py
    assert hr.check_closing_issue_parent({"number": 5, "parent_number": 20, "labels": []}) is None
    assert (
        hr.check_closing_issue_parent(
            {"number": 30, "parent_number": None, "labels": ["kind:goal"]}
        )
        is None
    )
    msg = hr.check_closing_issue_parent(
        {"number": 9, "parent_number": None, "labels": ["kind:bug"]}
    )
    assert msg is not None and "#9" in msg
    assert hr.closing_issues_missing_parent(
        [
            {"number": 5, "parent_number": 20, "labels": []},
            {"number": 9, "parent_number": None, "labels": ["kind:bug"]},
        ]
    ) == [9]


def test_cli_json_and_in_place_issue_update(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    patched: list[tuple[int, str]] = []
    monkeypatch.setattr(hr, "load_settings", lambda: dict(approvals.HYGIENE_DEFAULTS))
    monkeypatch.setattr(hr, "fetch_snapshot", lambda: ([], []))
    monkeypatch.setattr(hr, "update_report_issue", lambda n, md: patched.append((n, md)))

    assert hr.main(["--json", "--now", "2027-01-15T12:00:00Z"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["generated_at"] == "2027-01-15T12:00:00Z"

    assert hr.main(["--issue", "77", "--now", "2027-01-15T12:00:00Z"]) == 0
    assert len(patched) == 1 and patched[0][0] == 77 and hr.REPORT_MARKER in patched[0][1]
