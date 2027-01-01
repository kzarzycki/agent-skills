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
        "    sys.exit(1)\n"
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
