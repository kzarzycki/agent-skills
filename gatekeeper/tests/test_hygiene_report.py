"""Unit tests for hygiene_report.py and .gatekeeper.yml hygiene policy parsing (#5777, #5778)."""

from __future__ import annotations

import importlib.util
import json
import sys
import time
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


def test_f1_large_backlog_renders_under_github_issue_body_limit_with_accurate_overflow() -> None:
    issues = [
        {
            "number": i,
            "title": f"Unparented backlog item #{i} with a realistic descriptive title for testing",
            "body": "",
            "state": "OPEN",
            "updated_at": "2026-10-01T00:00:00Z" if i <= 400 else "2027-01-14T00:00:00Z",
            "labels": ["kind:enhancement"],
            "parent_number": None,
            "sub_issues_total": 0,
            "sub_issues_completed": 0,
        }
        for i in range(1, 901)
    ]
    report = hr.analyze(issues, [], dict(approvals.HYGIENE_DEFAULTS), now=NOW)
    uncapped = hr.render_markdown(report, max_chars=None)
    assert len(uncapped) > 100_000

    capped = hr.render_markdown(report)
    assert len(capped) <= hr.MAX_ISSUE_BODY_CHARS < hr.GITHUB_ISSUE_BODY_LIMIT
    assert "## Unparented issues (900)" in capped
    assert "## Stale issues — propose to close (400)" in capped
    assert f"- ... and {900 - hr.DEFAULT_MAX_SECTION_ITEMS} more" in capped
    assert f"- ... and {400 - hr.DEFAULT_MAX_SECTION_ITEMS} more" in capped


def test_f3_pr_readiness_review_decisions_and_unknown_mergeable() -> None:
    base = {
        "number": 1,
        "title": "PR",
        "state": "OPEN",
        "is_draft": False,
        "updated_at": "2027-01-14T00:00:00Z",
        "mergeable": "MERGEABLE",
        "checks_state": "SUCCESS",
    }
    assert hr.evaluate_pr_readiness(base | {"review_decision": None}, "t", NOW).blockers == (
        "ready to merge",
    )
    assert hr.evaluate_pr_readiness(base | {"review_decision": ""}, "t", NOW).blockers == (
        "ready to merge",
    )
    assert hr.evaluate_pr_readiness(base | {"review_decision": "APPROVED"}, "t", NOW).blockers == (
        "ready to merge",
    )
    assert hr.evaluate_pr_readiness(
        base | {"review_decision": "REVIEW_REQUIRED"}, "t", NOW
    ).blockers == ("awaiting review",)
    assert hr.evaluate_pr_readiness(
        base | {"review_decision": "CHANGES_REQUESTED"}, "t", NOW
    ).blockers == ("changes requested",)
    assert hr.evaluate_pr_readiness(
        base | {"review_decision": "APPROVED", "mergeable": "UNKNOWN"}, "t", NOW
    ).blockers == ("mergeability unknown",)


def test_f4_configured_goals_and_promises_are_roots_and_use_correct_rules() -> None:
    issues = [
        {
            "number": 50,
            "title": "Goal: latency",
            "body": "Measure: p95 < 100ms\nEnd: Q2 2027",
            "state": "OPEN",
            "updated_at": "2026-10-01T00:00:00Z",
            "labels": [],
            "parent_number": None,
        },
        {
            "number": 51,
            "title": "Promise: uptime",
            "body": "Limit: 99.9%\nMeasurement: synthetic probe",
            "state": "OPEN",
            "updated_at": "2026-10-01T00:00:00Z",
            "labels": [],
            "parent_number": None,
        },
        {
            "number": 52,
            "title": "Incomplete configured Goal",
            "body": "No measure or end yet.",
            "state": "OPEN",
            "updated_at": "2026-10-01T00:00:00Z",
            "labels": [],
            "parent_number": None,
        },
    ]
    cfg = approvals.HYGIENE_DEFAULTS | {"goals": ["50", "51", "52"]}
    report = hr.analyze(issues, [], cfg, now=NOW)
    assert report.unparented_issues == []
    assert report.stale_issues == []
    assert [(g.number, g.kind, g.missing) for g in report.incomplete_goals] == [
        (52, "goal", ("measure", "end"))
    ]


@pytest.mark.parametrize(
    "body,expected",
    [
        ("**Measure**: p95\n**End**: Q2", ()),
        ("## Success metric\np95\n## Done when\nQ2", ()),
        ("Make the front-end: nicer", ("measure", "end")),
        ("## Measure\n\n## End\n", ("measure", "end")),
        ("Measure:\nEnd:", ("measure", "end")),
    ],
)
def test_f7_goal_measure_and_end_detection(body: str, expected: tuple[str, ...]) -> None:
    rec = hr.evaluate_goal_governance({"number": 1, "title": "G", "body": body}, "goal")
    assert rec.missing == expected


def test_f8_stale_excludes_parents_with_open_children_roots_and_exempt_bugs() -> None:
    issues = [
        {
            "number": 60,
            "title": "Old epic with active child",
            "body": "",
            "state": "OPEN",
            "updated_at": "2026-10-01T00:00:00Z",
            "labels": ["epic"],
            "parent_number": 1,
        },
        {
            "number": 61,
            "title": "Active child",
            "body": "",
            "state": "OPEN",
            "updated_at": "2027-01-14T00:00:00Z",
            "labels": [],
            "parent_number": 60,
        },
        {
            "number": 62,
            "title": "API token leaked into CI logs",
            "body": "",
            "state": "OPEN",
            "updated_at": "2026-10-01T00:00:00Z",
            "labels": ["kind:bug"],
            "parent_number": 60,
        },
        {
            "number": 63,
            "title": "Crash deletes user's files",
            "body": "",
            "state": "OPEN",
            "updated_at": "2026-10-01T00:00:00Z",
            "labels": ["kind:bug"],
            "parent_number": 60,
        },
        {
            "number": 64,
            "title": "Old Goal root",
            "body": "Measure: x\nEnd: y",
            "state": "OPEN",
            "updated_at": "2026-10-01T00:00:00Z",
            "labels": ["kind:goal"],
            "parent_number": None,
        },
    ]
    report = hr.analyze(issues, [], dict(approvals.HYGIENE_DEFAULTS), now=NOW)
    assert report.stale_issues == []


def test_f6_configured_inbox_default_team_soft_limit_at_and_draft_filters() -> None:
    issues = [
        {
            "number": 10,
            "title": "Configured inbox without label",
            "body": "",
            "state": "OPEN",
            "updated_at": "2027-01-14T00:00:00Z",
            "labels": [],
            "parent_number": None,
        },
        {
            "number": 11,
            "title": "Child of configured inbox",
            "body": "",
            "state": "OPEN",
            "updated_at": "2027-01-13T00:00:00Z",
            "labels": [],
            "parent_number": 10,
        },
    ]
    prs = [
        # Unlabelled PR -> must route to "default" team, not "core"
        {
            "number": 301,
            "title": "Fresh draft",
            "state": "OPEN",
            "is_draft": True,
            "updated_at": "2027-01-10T00:00:00Z",  # 5d < 14d -> not stale
            "mergeable": "MERGEABLE",
            "review_decision": None,
            "checks_state": "SUCCESS",
            "labels": [],
        },
        # Old non-draft PR -> must NOT appear in stale_drafts
        {
            "number": 302,
            "title": "Old non-draft PR",
            "state": "OPEN",
            "is_draft": False,
            "updated_at": "2026-11-01T00:00:00Z",
            "mergeable": "MERGEABLE",
            "review_decision": None,
            "checks_state": "SUCCESS",
            "labels": ["area:core"],
        },
        {
            "number": 303,
            "title": "Second core PR",
            "state": "OPEN",
            "is_draft": False,
            "updated_at": "2027-01-14T00:00:00Z",
            "mergeable": "MERGEABLE",
            "review_decision": None,
            "checks_state": "SUCCESS",
            "labels": ["area:core"],
        },
    ]
    cfg = approvals.HYGIENE_DEFAULTS | {
        "triage_inbox": ["10"],
        "teams": [{"name": "core", "max_open_prs": 2}],
    }
    report = hr.analyze(issues, prs, cfg, now=NOW)
    assert [i["number"] for i in report.inbox_items] == [11]
    assert "default" in report.team_prs
    assert [p["number"] for p in report.team_prs["default"]["closest_to_done"]] == [301]
    # Exactly at soft limit (2/2) -> over_soft_limit is True
    assert report.team_prs["core"]["open_count"] == 2
    assert report.team_prs["core"]["over_soft_limit"] is True
    assert report.stale_drafts == []


def test_f2_and_f5_fetch_snapshot_pagination_patch_body_config_issue_and_check_pr_via_stub_gh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import os

    log_path = tmp_path / "gh.log"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "gh"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "args = sys.argv[1:]\n"
        "with open(os.environ['STUB_GH_LOG'], 'a') as f:\n"
        "    f.write(json.dumps(args) + '\\n')\n"
        "if args[:2] == ['api', 'graphql']:\n"
        "    query = next(a for a in args if a.startswith('query='))\n"
        "    cursor = next((a.split('=', 1)[1] for a in args if a.startswith('cursor=')), None)\n"
        "    if 'issues(' in query:\n"
        "        if cursor is None:\n"
        "            print(json.dumps({'data': {'repository': {'issues': {\n"
        "                'pageInfo': {'hasNextPage': True, 'endCursor': 'C1'},\n"
        "                'nodes': [{'number': 1, 'title': 'Child', 'body': '', 'state': 'OPEN', 'updatedAt': '2027-01-14T00:00:00Z',\n"
        "                           'issueType': None, 'labels': {'nodes': []}, 'assignees': {'nodes': []},\n"
        "                           'parent': {'number': 99}, 'subIssuesSummary': {'total': 0, 'completed': 0}}]\n"
        "            }}}}))\n"
        "        else:\n"
        "            print(json.dumps({'data': {'repository': {'issues': {\n"
        "                'pageInfo': {'hasNextPage': False, 'endCursor': None},\n"
        "                'nodes': [{'number': 2, 'title': 'Page2', 'body': '', 'state': 'OPEN', 'updatedAt': '2027-01-14T00:00:00Z',\n"
        "                           'issueType': None, 'labels': {'nodes': []}, 'assignees': {'nodes': []},\n"
        "                           'parent': None, 'subIssuesSummary': {'total': 0, 'completed': 0}}]\n"
        "            }}}}))\n"
        "    else:\n"
        "        print(json.dumps({'data': {'repository': {'pullRequests': {\n"
        "            'pageInfo': {'hasNextPage': False, 'endCursor': None},\n"
        "            'nodes': []\n"
        "        }}}}))\n"
        "elif args[:3] == ['api', '-X', 'PATCH']:\n"
        "    pass\n"
        "elif args == ['api', 'repos/{owner}/{repo}/pulls/500']:\n"
        "    print(json.dumps({'number': 500, 'body': 'Closes #1\\nCloses #2'}))\n"
        "elif args == ['api', 'repos/{owner}/{repo}/pulls/501']:\n"
        "    print(json.dumps({'number': 501, 'body': 'Closes #1'}))\n"
        "elif args == ['api', 'repos/{owner}/{repo}/issues/1']:\n"
        "    print(json.dumps({'number': 1, 'title': 'Parented', 'labels': []}))\n"
        "elif args == ['api', 'repos/{owner}/{repo}/issues/1/parent']:\n"
        "    print(json.dumps({'number': 99}))\n"
        "elif args == ['api', 'repos/{owner}/{repo}/issues/2']:\n"
        "    print(json.dumps({'number': 2, 'title': 'Orphan', 'labels': []}))\n"
        "elif args == ['api', 'repos/{owner}/{repo}/issues/2/parent']:\n"
        "    print('gh: Not Found (HTTP 404)', file=sys.stderr); sys.exit(1)\n"
        "else:\n"
        "    sys.exit(2)\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    monkeypatch.setenv("STUB_GH_LOG", str(log_path))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr(
        hr, "load_settings", lambda: approvals.HYGIENE_DEFAULTS | {"report_issue": 88}
    )

    issues, prs = hr.fetch_snapshot()
    assert [i["number"] for i in issues] == [1, 2]
    assert issues[0]["parent_number"] == 99
    assert issues[1]["parent_number"] is None
    assert prs == []

    # main() without --issue uses report_issue=88 from config and sends non-empty body
    assert hr.main(["--now", "2027-01-15T12:00:00Z"]) == 0
    logged = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    patch_calls = [c for c in logged if c[:3] == ["api", "-X", "PATCH"]]
    assert len(patch_calls) == 1
    assert patch_calls[0][3] == "repos/{owner}/{repo}/issues/88"
    body_arg = next(a for a in patch_calls[0] if a.startswith("body="))
    assert hr.REPORT_MARKER in body_arg and "#2 Page2" in body_arg

    # --check-pr fails (exit 1) when a closing issue lacks a parent, and passes (exit 0) when parented
    assert hr.main(["--check-pr", "500"]) == 1
    assert "#2 has no native parent issue" in capsys.readouterr().err
    assert hr.main(["--check-pr", "501", "--json"]) == 0
    check_payload = json.loads(capsys.readouterr().out)
    assert check_payload == {"pr": 501, "ok": True, "violations": []}


def test_nightly_hygiene_report_workflow_and_template() -> None:
    import re

    import yaml

    repo_root = Path(__file__).resolve().parents[2]
    for rel in (
        ".github/workflows/hygiene-report.yml",
        "gatekeeper/skills/gatekeeper/hygiene-report.yml",
    ):
        text = (repo_root / rel).read_text(encoding="utf-8")
        data = yaml.safe_load(text)
        triggers = data.get("on") or data.get(True)
        assert triggers["schedule"]
        assert "workflow_dispatch" in triggers
        assert data["permissions"]["issues"] == "write"
        assert data["permissions"]["checks"] == "read"
        assert data["permissions"]["statuses"] == "read"
        run_cmds = "\n".join(
            str(step.get("run") or "") for step in data["jobs"]["report"]["steps"] if "run" in step
        )
        assert re.search(r'uv run [^\n]*hygiene_report\.py"? --out hygiene-report\.md', run_cmds)
        assert re.search(r'cat hygiene-report\.md >> "\$GITHUB_STEP_SUMMARY"', run_cmds)


def _issue(number: int, **overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "number": number,
        "title": f"Issue {number}",
        "body": "",
        "state": "OPEN",
        "updated_at": "2027-01-14T00:00:00Z",
        "labels": [],
        "parent_number": None,
        "sub_issues_total": 0,
        "sub_issues_completed": 0,
    }
    base.update(overrides)
    return base


def test_size_cap_fallback_steps_individually() -> None:
    # 1. Halving item_limit brings report under cap without shrinking titles to 80 chars
    long_title = "T" * 100
    many = [_issue(i, title=f"{long_title} {i}") for i in range(1, 25)]
    rep_many = hr.analyze(many, [], approvals.HYGIENE_DEFAULTS, now=NOW)
    full = hr.render_markdown(rep_many, max_chars=None)
    # Pick a cap smaller than full (all 24 items) but large enough for 12 items with full 100-char titles
    mid_cap = len(full) - 400
    halved = hr.render_markdown(rep_many, max_chars=mid_cap, max_section_items=24)
    assert len(halved) <= mid_cap
    assert long_title in halved  # title_limit=80 was NOT triggered
    assert "... and " in halved

    # 2. title_limit=80 brings a 1-item-per-section report under cap without dropping to item_limit=0
    huge_title = "X" * 240
    one_huge = hr.analyze([_issue(1, title=huge_title)], [], approvals.HYGIENE_DEFAULTS, now=NOW)
    at_1_full = hr.render_markdown(one_huge, max_chars=None)
    at_1_short = hr._render_with_limit(one_huge, item_limit=1, title_limit=80)
    cap_title = (len(at_1_full) + len(at_1_short)) // 2
    assert len(at_1_short) <= cap_title < len(at_1_full)
    md_title = hr.render_markdown(one_huge, max_chars=cap_title, max_section_items=1)
    assert len(md_title) <= cap_title
    assert "- #1 " in md_title  # item still shown, not dropped to item_limit=0
    assert huge_title not in md_title

    # 3. item_limit=0 brings report under cap without final hard-truncation notice
    at_0 = hr._render_with_limit(one_huge, item_limit=0, title_limit=60)
    cap_zero = (len(at_1_short) + len(at_0)) // 2
    assert len(at_0) <= cap_zero < len(at_1_short)
    md_zero = hr.render_markdown(one_huge, max_chars=cap_zero, max_section_items=1)
    assert len(md_zero) <= cap_zero
    assert "- #1 " not in md_zero
    assert "_Report truncated to fit" not in md_zero

    # 4. Final hard truncation adds notice when even item_limit=0 exceeds cap
    md_final = hr.render_markdown(one_huge, max_chars=120, max_section_items=1)
    assert len(md_final) <= 120
    assert "_Report truncated to fit GitHub's issue body size limit._" in md_final


def test_fetch_snapshot_paginates_prs() -> None:
    def runner(*args: str) -> str:
        query = next(a for a in args if a.startswith("query="))
        cursor = next((a.split("=", 1)[1] for a in args if a.startswith("cursor=")), None)
        if "issues(" in query:
            return json.dumps(
                {
                    "data": {
                        "repository": {
                            "issues": {
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                                "nodes": [],
                            }
                        }
                    }
                }
            )
        if cursor is None:
            return json.dumps(
                {
                    "data": {
                        "repository": {
                            "pullRequests": {
                                "pageInfo": {"hasNextPage": True, "endCursor": "P1"},
                                "nodes": [
                                    {
                                        "number": 10,
                                        "title": "PR1",
                                        "state": "OPEN",
                                        "isDraft": False,
                                        "updatedAt": "2027-01-14T00:00:00Z",
                                        "mergeable": "MERGEABLE",
                                        "reviewDecision": None,
                                        "headRefName": "b1",
                                        "labels": {"nodes": []},
                                        "commits": {"nodes": []},
                                    }
                                ],
                            }
                        }
                    }
                }
            )
        return json.dumps(
            {
                "data": {
                    "repository": {
                        "pullRequests": {
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                            "nodes": [
                                {
                                    "number": 11,
                                    "title": "PR2",
                                    "state": "OPEN",
                                    "isDraft": False,
                                    "updatedAt": "2027-01-14T00:00:00Z",
                                    "mergeable": "MERGEABLE",
                                    "reviewDecision": None,
                                    "headRefName": "b2",
                                    "labels": {"nodes": []},
                                    "commits": {"nodes": []},
                                }
                            ],
                        }
                    }
                }
            }
        )

    _, prs = hr.fetch_snapshot(runner)
    assert [p["number"] for p in prs] == [10, 11]


def test_closing_refs_keywords_quoted_qualified_urls_and_check_pr_edge_cases() -> None:
    import subprocess

    body = (
        "`Closes #1`\n"
        "```\nFixes #2\n```\n"
        "<!-- Resolves #3 -->\n"
        "Implements #4\n"
        "Fixes #10, fixed #11, resolve #12, resolved #13\n"
        "Closes o/r#14 and closes https://github.com/o/r/issues/15\n"
        "Closes other/repo#16\n"
    )
    assert hr.parse_closing_issue_numbers(body) == [10, 11, 12, 13, 14, 15, 16]
    assert hr.parse_closing_issue_numbers(body, repo="o/r") == [10, 11, 12, 13, 14, 15]

    # check_pr_closing_parents respects configured goals and kind:goal labels
    def runner_roots(*args: str) -> str:
        path = args[-1]
        if path.endswith("pulls/7"):
            return json.dumps({"body": "Closes o/r#50\nFixes https://github.com/o/r/issues/51"})
        if path.endswith("issues/50"):
            return json.dumps({"number": 50, "title": "Configured goal", "labels": []})
        if path.endswith("issues/51"):
            return json.dumps(
                {"number": 51, "title": "Labeled goal", "labels": [{"name": "kind:goal"}]}
            )
        if path.endswith("/parent"):
            raise subprocess.CalledProcessError(1, ["gh", *args], stderr="gh: Not Found (HTTP 404)")
        raise AssertionError(f"unexpected call: {args}")

    cfg = approvals.HYGIENE_DEFAULTS | {"goals": ["50"]}
    assert hr.check_pr_closing_parents(7, cfg, runner_roots) == []

    # 502 on /parent must raise instead of falsely reporting missing parent
    def runner_502(*args: str) -> str:
        if args[-1].endswith("pulls/8"):
            return json.dumps({"body": "Closes #5"})
        if args[-1].endswith("/parent"):
            raise subprocess.CalledProcessError(
                1, ["gh", *args], stderr="gh: Bad Gateway (HTTP 502)"
            )
        return json.dumps({"number": 5, "title": "t", "labels": []})

    with pytest.raises(subprocess.CalledProcessError):
        hr.check_pr_closing_parents(8, approvals.HYGIENE_DEFAULTS, runner_502)


def test_stale_exempt_reverse_leak_order_and_sub_issue_summary_children() -> None:
    assert hr.is_stale_exempt(_issue(1, title="Handler leaked API token to stderr"))
    # Parent with open children only in sub_issues_summary (not in issues list) is not stale
    parent = _issue(
        70,
        labels=["epic"],
        parent_number=1,
        updated_at="2026-10-01T00:00:00Z",
        sub_issues_total=3,
        sub_issues_completed=1,
    )
    report = hr.analyze([parent], [], approvals.HYGIENE_DEFAULTS, now=NOW)
    assert [i["number"] for i in report.stale_issues] == []


def test_f18_goal_and_promise_wording_and_configured_kind_inference() -> None:
    # Goal wording variants (Repro K)
    for body in (
        "## Measurement\np95\n## End\nQ2",
        "## Success metrics\np95\n## End\nQ2",
        "**Measure:** p95\n**End:** Q2",
        "Measure:\n- p95\nEnd:\n- Q2",
        "| Measure | p95 |\n| End | Q2 |",
    ):
        assert hr.evaluate_goal_governance(_issue(1, body=body), "goal").missing == ()

    # Configured Promise/Goal disambiguation (Repro J + mutation tests)
    cfg = approvals.HYGIENE_DEFAULTS | {"goals": ["51"]}
    for title, body, expected_kind, expected_missing in (
        ("Uptime", "Limit: 99%\nMeasurement: probe", "promise", ()),
        ("Uptime", "SLO: 99%\nMeasurement: probe\nEnd: never (standing)", "promise", ()),
        ("Promise: uptime", "Limit: 99%\nMeasurement: probe\nEnd: never", "promise", ()),
        ("Promise: uptime", "Measurement: probe", "promise", ("limit/SLO",)),
        ("Ship the promise-based API", "Measure: p95\nEnd: Q2", "goal", ()),
        ("Tighten latency", "Limit: 200ms\nMeasure: p95\nEnd: Q2", "goal", ()),
        ("Uptime", "## Limit\n99%\n## Measurement\nprobe", "promise", ()),
    ):
        rep = hr.analyze(
            [_issue(51, title=title, body=body, updated_at="2026-10-01T00:00:00Z")],
            [],
            cfg,
            now=NOW,
        )
        assert rep.unparented_issues == []
        assert rep.stale_issues == []
        assert len(rep.goal_governance) == 1
        assert rep.goal_governance[0].kind == expected_kind
        assert rep.goal_governance[0].missing == expected_missing


def test_f22_blank_field_stops_at_next_label_or_heading_and_skips_table_separator() -> None:
    # Full report catches blank Measure followed by filled End
    rep = hr.analyze(
        [
            _issue(
                50,
                labels=["kind:goal"],
                title="Goal: faster CI",
                body="Measure:\nEnd: 2027-06-30",
            )
        ],
        [],
        approvals.HYGIENE_DEFAULTS,
        now=NOW,
    )
    assert [(g.number, g.missing) for g in rep.incomplete_goals] == [(50, ("measure",))]

    # Blank field followed by filled Label: value, blank line + label, bulleted label, heading, or table separator
    for kind, body, expected_missing in (
        ("goal", "Measure:\nEnd: 2027-06-01", ("measure",)),
        ("goal", "Measure:\n\nEnd: Q2", ("measure",)),
        ("goal", "- Measure:\n- End: Q2", ("measure",)),
        ("goal", "End:\nOwner: @alice\nMeasure: p95", ("end",)),
        ("goal", "End:\nMeasure: p95", ("end",)),
        ("promise", "Limit:\nMeasure: p95", ("limit/SLO",)),
        ("promise", "Limit:\nMeasurement: probe", ("limit/SLO",)),
        ("goal", "Measure:\n## End\n2027-06-30", ("measure",)),
        ("goal", "| Measure | --- |\n| End | 2027-06-30 |", ("measure",)),
        ("goal", "Measure:\nhttps://example.com/metrics\nEnd: 2027-06-30", ()),
    ):
        assert hr.evaluate_goal_governance(_issue(1, body=body), kind).missing == expected_missing


def test_f28_blank_bold_and_underscore_fields_are_reported_missing() -> None:
    for kind, body, expected_missing in (
        ("goal", "**Measure:**\n**End:** 2027-06-30", ("measure",)),
        ("goal", "**Measure:**\r\n**End:** 2027-06-30\r\n", ("measure",)),
        ("goal", "- **Measure:**\n- **End:** Q2", ("measure",)),
        ("goal", "__Measure:__\n__End:__ Q2", ("measure",)),
        ("goal", "**Measure:** p95\n**End:**", ("end",)),
        ("goal", "**Measure:** \n**End:** \n", ("measure", "end")),
        ("promise", "**Limit:**\n**Measurement:** probe", ("limit/SLO",)),
        ("goal", "**Measure**:\n**End**: Q2", ("measure",)),
        ("goal", "**Measure:** p95\n**End:** Q2", ()),
        ("goal", "**Measure:**\np95 under 10 min\n**End:**\nQ2", ()),
        ("goal", "Measure: **p95**\nEnd: Q2", ()),
    ):
        rep = hr.analyze(
            [_issue(50, labels=[f"kind:{kind}"], title="faster CI", body=body)],
            [],
            dict(approvals.HYGIENE_DEFAULTS),
            now=NOW,
        )
        expected = [(50, expected_missing)] if expected_missing else []
        assert [(g.number, g.missing) for g in rep.incomplete_goals] == expected


def test_f29_next_line_stop_rule_edge_cases() -> None:
    for kind, body, expected_missing in (
        ("goal", "Measure:\nEnd:2027-06-30", ("measure",)),
        ("goal", "Measure:\nEnd (date): 2027-06-30\nEnd: Q2", ("measure",)),
        ("goal", "Measure:\n| End | Q2 |", ("measure",)),
        ("goal", "+ Measure:\n+ End: Q2", ("measure",)),
        ("goal", "### Measure\nEnd: Q2", ("measure",)),
        ("goal", "### Measure\n\n### End\n\nQ2", ("measure",)),
        ("goal", "Measure:\np95 CI time: under 10 min\nEnd: Q2", ()),
        ("goal", "Measure:\n- CI time: p95 under 10 min\nEnd: Q2", ()),
        ("goal", "Measure:\n10:30 daily count\nEnd: Q2", ()),
        ("goal", "+ Measure: p95\n+ End: Q2", ()),
    ):
        assert hr.evaluate_goal_governance(_issue(1, body=body), kind).missing == expected_missing


def test_f26_promise_title_edge_cases() -> None:
    cfg = approvals.HYGIENE_DEFAULTS | {"goals": ["51"]}
    for title, body, expected_kind, expected_missing in (
        ("[Promise] uptime", "Measurement: probe", "promise", ("limit/SLO",)),
        ("Promise - uptime", "Measurement: probe", "promise", ("limit/SLO",)),
        ("Uptime promise", "Measurement: probe", "promise", ("limit/SLO",)),
        ("Promise-based API rollout", "Measure: p95\nEnd: Q2", "goal", ()),
    ):
        rep = hr.analyze([_issue(51, title=title, body=body)], [], cfg, now=NOW)
        assert len(rep.goal_governance) == 1
        assert rep.goal_governance[0].kind == expected_kind
        assert rep.goal_governance[0].missing == expected_missing


def test_f24_and_f27_fetch_pr_closing_issues_base_repo_filter_and_410_parent() -> None:
    import subprocess

    fetched: list[str] = []

    def runner(*args: str) -> str:
        path = args[-1]
        fetched.append(path)
        if path.endswith("pulls/9"):
            return json.dumps(
                {
                    "base": {"repo": {"full_name": "o/r"}},
                    "body": "Closes #50\nCloses other/repo#99",
                }
            )
        if path.endswith("issues/50"):
            return json.dumps({"number": 50, "title": "Local issue", "labels": []})
        if path.endswith("issues/50/parent"):
            raise subprocess.CalledProcessError(
                1, ["gh", *args], stderr="gh: This issue was deleted (HTTP 410)"
            )
        raise AssertionError(f"unexpected call: {args}")

    issues = hr.fetch_pr_closing_issues(9, runner=runner)
    assert [i["number"] for i in issues] == [50]
    assert issues[0]["parent_number"] is None
    assert not any("issues/99" in p for p in fetched)

    def runner_502_404(*args: str) -> str:
        path = args[-1]
        if path.endswith("pulls/10"):
            return json.dumps({"body": "Closes #404"})
        if path.endswith("issues/404"):
            return json.dumps({"number": 404, "title": "Issue 404", "labels": []})
        if path.endswith("issues/404/parent"):
            raise subprocess.CalledProcessError(
                1,
                ["gh", *args],
                stderr="gh: Bad Gateway (HTTP 502) fetching repos/o/r/issues/404/parent",
            )
        raise AssertionError(f"unexpected call: {args}")

    with pytest.raises(subprocess.CalledProcessError):
        hr.fetch_pr_closing_issues(10, runner=runner_502_404)


def test_f32_f33_f34_bold_multiword_labels_heading_stops_and_plus_bullets() -> None:
    for kind, body, expected_missing in (
        # F32 / F5 / F9: stop at any bold/underscore multi-word label (including punctuation, parens, >5 words, no space)
        ("goal", "Measure:\n**Target Owner:** @alice\nEnd: Q2", ("measure",)),
        ("goal", "Measure:\n**Target Owner**: @alice\nEnd: Q2", ("measure",)),
        ("goal", "Measure:\n__Due Date:__ 2027-06-30\nEnd: Q2", ("measure",)),
        ("goal", "Measure:\n__Due Date__: 2027-06-30\nEnd: Q2", ("measure",)),
        ("goal", "Measure:\n- **Blast Radius:** ci\nEnd: Q2", ("measure",)),
        ("goal", "Measure:\n* **Parent epic:** #12\nEnd: Q2", ("measure",)),
        ("goal", "Measure:\n**Target Owner:**\nEnd: Q2", ("measure",)),
        ("goal", "Measure:\n**Who signs off on the result:** @a\nEnd: Q2", ("measure",)),
        ("goal", "Measure:\n**Owner's team:** x\nEnd: Q2", ("measure",)),
        ("goal", "Measure:\n**Owner / team:** x\nEnd: Q2", ("measure",)),
        ("goal", "Measure:\n**Risks & limits:** x\nEnd: Q2", ("measure",)),
        ("goal", "Measure:\n**2027 owner:** x\nEnd: Q2", ("measure",)),
        ("goal", "Measure:\n**Parent epic:**#12\nEnd: Q2", ("measure",)),
        ("goal", "Measure:\n**Target Owner (team):** x\nEnd: Q2", ("measure",)),
        # Bold value without colon (or colon after closing bold) is NOT a label
        ("goal", "Measure:\n**p95 latency** under 100ms\nEnd: Q2", ()),
        ("goal", "Measure:\n**p95** under 10: ok\nEnd: Q2", ()),
        # F12: bold/underscore label ends at its first closing marker
        ("goal", "Measure:\n**a** and **b**: c\nEnd: Q2", ()),
        ("goal", "Measure:\n__a__ and __b__: c\nEnd: Q2", ()),
        # F33: under a heading, stop only at known field names (not arbitrary single-word labels)
        ("goal", "### Measure\n- Target: p95 < 100ms\n### End\nDate: 2027-06-30", ()),
        ("promise", "## Limit\n- Target: 99.9% uptime\n## Measurement\n- Probe: synthetic", ()),
        ("goal", "### Measure\n**End:** 2027-06-30", ("measure",)),
        # F34: + bullet in label_only_re extracts next-line value
        ("goal", "+ Measure:\np95 under 10 min\n+ End:\nQ2", ()),
        # F4: URI whose scheme is a known field name is a value, not a field label ((?!//) guard)
        ("goal", "Measure:\nslo://dash/p95\nEnd: Q2", ()),
        ("promise", "Limit:\nmetrics://dash/p95\nMeasured by: x", ()),
        ("promise", "## Limit\nslo://api/latency\n## Measurement\nprobe", ()),
    ):
        assert hr.evaluate_goal_governance(_issue(1, body=body), kind).missing == expected_missing


def test_field_label_line_re_linear_time_on_long_whitespace_runs() -> None:
    # F10: dropping redundant [ \t]* before :\*\* and :__ prevents quadratic backtracking
    for line in (
        "**a" + " " * 60_000,
        "**a" + "\t" * 60_000,
        "__a" + " " * 60_000,
        "__a" + "\t" * 60_000,
    ):
        start = time.perf_counter()
        assert hr._FIELD_LABEL_LINE_RE.match(line) is None
        elapsed = time.perf_counter() - start
        assert elapsed < 0.5, f"regex took {elapsed:.3f}s on 60k whitespace input"


def test_goal_measure_heading_with_target_bullet_extracts_threshold() -> None:
    body = "### Measure\n- Target: <= 100ms\n### End\nDate: 2027-06-30"
    issue = _issue(1, body=body)
    record = hr.evaluate_goal_governance(issue, "goal")
    assert record.missing == ()
    charter = hr.parse_goal_charter(issue, "goal")
    assert charter.measure == "- Target: <= 100ms"
    assert charter.limit == "<= 100ms"
    assert hr.parse_threshold(charter.limit) == ("<=", 100.0)
