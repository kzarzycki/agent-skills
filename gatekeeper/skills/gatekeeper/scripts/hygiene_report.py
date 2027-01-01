#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Deterministic nightly backlog & PR hygiene report (#5777, #5778).

    uv run scripts/hygiene_report.py [--issue <n>] [--out <path>] [--json] [--now <iso>]

Counts and lists unparented issues, triage-inbox items, parents nearing GitHub's 100-sub-issue
ceiling (total open + closed), closed parents with open children, Goals missing a measure/end
(and Standing Promises missing limit/measurement), stale-issue close proposals (exempting
data-loss/privacy/security bugs), open PRs per team (closest to done + blockers), and unmoved
draft PRs. Pure deterministic code; never blocks starts or auto-closes issues or PRs.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gatekeeper import HYGIENE_DEFAULTS, Refused, hygiene_settings, project, toplevel

REPO = "repos/{owner}/{repo}"
REPORT_MARKER = "<!-- hygiene-report -->"
GITHUB_SUB_ISSUE_LIMIT = 100
DEFAULT_TEAM_SOFT_LIMIT = 20

# Extension point for #5781 (unowned Goals/Promises and measurement states)
MEASUREMENT_STATES = ("green", "near-limit", "red", "unknown")

ROOT_LABELS = frozenset({"kind:goal", "kind:promise"})
ROOT_ISSUE_TYPES = frozenset({"goal", "promise"})

_GOAL_MEASURE_RE = re.compile(
    r"(?im)(?:^#+\s*measure\b|\b(?:measure|metric|success\s+metric|measured\s+by|kpi)\s*:)"
)
_GOAL_END_RE = re.compile(
    r"(?im)(?:^#+\s*(?:end|done|exit)\b|\b(?:end|done\s+when|closes?\s+when|target\s+date|exit\s+criteria)\s*:)"
)
_PROMISE_LIMIT_RE = re.compile(
    r"(?im)(?:^#+\s*(?:limit|slo|threshold|budget)\b|\b(?:limit|slo|threshold|budget|ceiling)\s*:)"
)
_PROMISE_MEASUREMENT_RE = re.compile(
    r"(?im)(?:^#+\s*(?:measurement|measure|turns\s+red)\b|\b(?:measurement|measure|measured\s+by|turns\s+red)\s*:)"
)
_EXEMPT_STALE_LABELS = frozenset(
    {
        "security",
        "privacy",
        "data-loss",
        "area:security",
        "area:privacy",
        "kind:security",
        "risk:critical",
    }
)
_EXEMPT_STALE_TEXT_RE = re.compile(
    r"(?i)\b(?:data[\s-]?loss|privacy|security|vulnerability|cve-\d{4}-\d+)\b"
)


@dataclass(frozen=True)
class GoalGovernanceRecord:
    """Goal/Standing Promise health entry, with extension fields for #5781."""

    number: int
    title: str
    kind: str  # "goal" or "promise"
    missing: tuple[str, ...]
    owner: str | None = None
    measurement_state: str = "unknown"


@dataclass(frozen=True)
class PrReadiness:
    number: int
    title: str
    team: str
    is_draft: bool
    blockers: tuple[str, ...]
    score: int
    updated_days_ago: int
    head_ref: str = ""


@dataclass(frozen=True)
class HygieneReport:
    generated_at: str
    unparented_issues: list[dict[str, Any]]
    inbox_items: list[dict[str, Any]]
    parents_near_limit: list[dict[str, Any]]
    closed_parents_with_open_children: list[dict[str, Any]]
    incomplete_goals: list[GoalGovernanceRecord]
    stale_issues: list[dict[str, Any]]
    team_prs: dict[str, dict[str, Any]]
    stale_drafts: list[dict[str, Any]]
    goal_governance: list[GoalGovernanceRecord] = field(default_factory=list)
    extra_sections: list[tuple[str, list[str]]] = field(default_factory=list)


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    cleaned = ts.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _parse_issue_numbers(raw: Sequence[Any]) -> set[int]:
    out: set[int] = set()
    for item in raw:
        cleaned = str(item).strip().lstrip("#")
        if cleaned.isdigit() and int(cleaned) > 0:
            out.add(int(cleaned))
    return out


def _labels_lower(item: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    for lbl in item.get("labels") or ():
        name = lbl["name"] if isinstance(lbl, dict) else str(lbl)
        out.add(name.strip().lower())
    return out


def is_root_issue(
    issue: dict[str, Any],
    *,
    inbox_label: str = "triage:inbox",
    configured_inboxes: set[int] | None = None,
) -> bool:
    """Whether an issue is a hierarchy root (Goal, Standing Promise, or triage-inbox container)."""
    if configured_inboxes and issue.get("number") in configured_inboxes:
        return True
    labels = _labels_lower(issue)
    if labels & (ROOT_LABELS | {inbox_label.lower()}):
        return True
    issue_type = str(issue.get("issue_type") or "").strip().lower()
    return issue_type in ROOT_ISSUE_TYPES


def check_closing_issue_parent(
    issue: dict[str, Any],
    *,
    inbox_label: str = "triage:inbox",
    configured_inboxes: set[int] | None = None,
) -> str | None:
    """Helper for `pr_lint` (#5775): verify a closing issue has a native parent (or is a root)."""
    if is_root_issue(issue, inbox_label=inbox_label, configured_inboxes=configured_inboxes):
        return None
    parent = issue.get("parent_number")
    if isinstance(parent, int) and parent > 0:
        return None
    num = issue.get("number")
    return f"#{num} has no native parent issue (repaired on open by hierarchy-repair.yml or set via --parent)"


def closing_issues_missing_parent(
    issues: Sequence[dict[str, Any]],
    *,
    inbox_label: str = "triage:inbox",
    configured_inboxes: set[int] | None = None,
) -> list[int]:
    """Return sorted issue numbers from `issues` that lack a native parent."""
    missing = [
        int(item["number"])
        for item in issues
        if check_closing_issue_parent(
            item, inbox_label=inbox_label, configured_inboxes=configured_inboxes
        )
        is not None
    ]
    return sorted(missing)


def is_stale_exempt(issue: dict[str, Any]) -> bool:
    """Data-loss, privacy, and security bugs are unconditionally exempt from staleness proposals."""
    labels = _labels_lower(issue)
    if labels & _EXEMPT_STALE_LABELS:
        return True
    text = f"{issue.get('title') or ''}\n{issue.get('body') or ''}"
    return bool(_EXEMPT_STALE_TEXT_RE.search(text))


def _goal_kind(issue: dict[str, Any], configured_goals: set[int]) -> str | None:
    labels = _labels_lower(issue)
    issue_type = str(issue.get("issue_type") or "").strip().lower()
    if "kind:promise" in labels or issue_type == "promise":
        return "promise"
    if "kind:goal" in labels or issue_type == "goal" or issue.get("number") in configured_goals:
        return "goal"
    return None


def evaluate_goal_governance(
    issue: dict[str, Any],
    kind: str,
    *,
    evaluator: Callable[[dict[str, Any], str], tuple[str | None, str]] | None = None,
) -> GoalGovernanceRecord:
    """Check Goal measure/end or Standing Promise limit/measurement, with #5781 extension hook."""
    body = str(issue.get("body") or "")
    missing: list[str] = []
    if kind == "promise":
        if not _PROMISE_LIMIT_RE.search(body):
            missing.append("limit/SLO")
        if not _PROMISE_MEASUREMENT_RE.search(body):
            missing.append("measurement")
    else:
        if not _GOAL_MEASURE_RE.search(body):
            missing.append("measure")
        if not _GOAL_END_RE.search(body):
            missing.append("end")

    owner: str | None = issue.get("owner")
    if owner is None:
        assignees = issue.get("assignees") or ()
        if assignees:
            first = assignees[0]
            owner = first["login"] if isinstance(first, dict) else str(first)
    measurement_state = str(issue.get("measurement_state") or "unknown")
    if evaluator is not None:
        owner, measurement_state = evaluator(issue, kind)
    if measurement_state not in MEASUREMENT_STATES:
        measurement_state = "unknown"
    return GoalGovernanceRecord(
        number=int(issue["number"]),
        title=str(issue.get("title") or ""),
        kind=kind,
        missing=tuple(missing),
        owner=owner,
        measurement_state=measurement_state,
    )


def _match_team(pr: dict[str, Any], team_names: set[str]) -> str:
    labels = _labels_lower(pr)
    for name in sorted(team_names):
        low = name.lower()
        if f"team:{low}" in labels or f"area:{low}" in labels or low in labels:
            return name
    return "default"


def evaluate_pr_readiness(pr: dict[str, Any], team: str, now: datetime) -> PrReadiness:
    """Compute deterministic closeness-to-done score and concrete blockers for an open PR."""
    is_draft = bool(pr.get("is_draft"))
    blockers: list[str] = []
    score = 0

    if is_draft:
        blockers.append("draft")
    else:
        score += 40

    checks = str(pr.get("checks_state") or "UNKNOWN").upper()
    if checks == "SUCCESS":
        score += 30
    elif checks in ("FAILURE", "ERROR"):
        blockers.append("failing checks")
    elif checks in ("PENDING", "EXPECTED"):
        blockers.append("pending checks")
        score += 10
    else:
        blockers.append("checks unknown")

    mergeable = str(pr.get("mergeable") or "UNKNOWN").upper()
    if mergeable == "MERGEABLE":
        score += 15
    elif mergeable == "CONFLICTING":
        blockers.append("merge conflict")

    review = str(pr.get("review_decision") or "").upper()
    if review == "APPROVED":
        score += 20
    elif review == "CHANGES_REQUESTED":
        blockers.append("changes requested")
    else:
        blockers.append("awaiting review")

    if not blockers:
        blockers.append("ready to merge")

    updated = _parse_iso(pr.get("updated_at"))
    days_ago = max(0, (now - updated).days) if updated else 0
    return PrReadiness(
        number=int(pr["number"]),
        title=str(pr.get("title") or ""),
        team=team,
        is_draft=is_draft,
        blockers=tuple(blockers),
        score=score,
        updated_days_ago=days_ago,
        head_ref=str(pr.get("head_ref") or ""),
    )


def analyze(
    issues: Sequence[dict[str, Any]],
    prs: Sequence[dict[str, Any]],
    settings: dict[str, Any],
    *,
    now: datetime | None = None,
    goal_evaluator: Callable[[dict[str, Any], str], tuple[str | None, str]] | None = None,
    extra_sections: Sequence[tuple[str, list[str]]] = (),
) -> HygieneReport:
    """Build the deterministic nightly hygiene report from normalized issue and PR snapshots."""
    ref_now = now or datetime.now(timezone.utc)
    inbox_label = str(settings.get("triage_inbox_label") or "triage:inbox")
    configured_inboxes = _parse_issue_numbers(settings.get("triage_inbox") or ())
    configured_goals = _parse_issue_numbers(settings.get("goals") or ())
    warn_at = int(settings.get("sub_issue_warn_at") or HYGIENE_DEFAULTS["sub_issue_warn_at"])
    stale_issue_days = int(settings.get("stale_issue_days") or HYGIENE_DEFAULTS["stale_issue_days"])
    stale_draft_days = int(settings.get("stale_draft_days") or HYGIENE_DEFAULTS["stale_draft_days"])

    by_number = {int(item["number"]): item for item in issues}
    inbox_numbers = set(configured_inboxes)
    for item in issues:
        if inbox_label.lower() in _labels_lower(item):
            inbox_numbers.add(int(item["number"]))

    open_issues = [item for item in issues if str(item.get("state") or "").upper() == "OPEN"]
    unparented: list[dict[str, Any]] = []
    inbox_items: list[dict[str, Any]] = []
    stale_issues: list[dict[str, Any]] = []
    goal_records: list[GoalGovernanceRecord] = []

    children_by_parent: dict[int, list[dict[str, Any]]] = {}
    for item in open_issues:
        parent_num = item.get("parent_number")
        if isinstance(parent_num, int) and parent_num > 0:
            children_by_parent.setdefault(parent_num, []).append(item)

        if not is_root_issue(
            item, inbox_label=inbox_label, configured_inboxes=inbox_numbers
        ) and not (isinstance(parent_num, int) and parent_num > 0):
            unparented.append(
                {
                    "number": int(item["number"]),
                    "title": str(item.get("title") or ""),
                    "labels": sorted(_labels_lower(item)),
                }
            )

        if isinstance(parent_num, int) and parent_num in inbox_numbers:
            updated = _parse_iso(item.get("updated_at"))
            inbox_items.append(
                {
                    "number": int(item["number"]),
                    "title": str(item.get("title") or ""),
                    "inbox": parent_num,
                    "age_days": max(0, (ref_now - updated).days) if updated else 0,
                }
            )

        if kind := _goal_kind(item, configured_goals):
            goal_records.append(evaluate_goal_governance(item, kind, evaluator=goal_evaluator))

        updated = _parse_iso(item.get("updated_at"))
        if (
            updated is not None
            and (ref_now - updated).days >= stale_issue_days
            and not is_root_issue(item, inbox_label=inbox_label, configured_inboxes=inbox_numbers)
            and not is_stale_exempt(item)
        ):
            stale_issues.append(
                {
                    "number": int(item["number"]),
                    "title": str(item.get("title") or ""),
                    "idle_days": (ref_now - updated).days,
                }
            )

    # Parents nearing 100 total (open + closed) sub-issues
    parents_near_limit: list[dict[str, Any]] = []
    for item in issues:
        total = int(item.get("sub_issues_total") or 0)
        if total >= warn_at:
            completed = int(item.get("sub_issues_completed") or 0)
            open_count = max(0, total - completed)
            parents_near_limit.append(
                {
                    "number": int(item["number"]),
                    "title": str(item.get("title") or ""),
                    "state": str(item.get("state") or "").upper(),
                    "total": total,
                    "open": open_count,
                    "closed": completed,
                }
            )
    parents_near_limit.sort(key=lambda row: (-row["total"], row["number"]))

    # Closed parents with open children
    closed_parents: list[dict[str, Any]] = []
    for parent_num, open_children in sorted(children_by_parent.items()):
        parent = by_number.get(parent_num)
        if parent is not None and str(parent.get("state") or "").upper() != "OPEN":
            closed_parents.append(
                {
                    "number": parent_num,
                    "title": str(parent.get("title") or ""),
                    "open_children": sorted(int(child["number"]) for child in open_children),
                }
            )

    incomplete_goals = [rec for rec in goal_records if rec.missing]

    # PRs (#5778): per-team soft WIP + closest to done + blockers + stale drafts (never auto-closed)
    team_limits: dict[str, int] = {
        str(row["name"]): int(row["max_open_prs"]) for row in settings.get("teams") or ()
    }
    team_names = set(team_limits)
    grouped: dict[str, list[PrReadiness]] = {name: [] for name in team_limits}
    stale_drafts: list[dict[str, Any]] = []

    open_prs = [pr for pr in prs if str(pr.get("state") or "OPEN").upper() == "OPEN"]
    for pr in open_prs:
        team = _match_team(pr, team_names)
        readiness = evaluate_pr_readiness(pr, team, ref_now)
        grouped.setdefault(team, []).append(readiness)
        if readiness.is_draft and readiness.updated_days_ago >= stale_draft_days:
            stale_drafts.append(
                {
                    "number": readiness.number,
                    "title": readiness.title,
                    "team": team,
                    "idle_days": readiness.updated_days_ago,
                    "head_ref": readiness.head_ref,
                }
            )

    team_prs: dict[str, dict[str, Any]] = {}
    for team, entries in sorted(grouped.items()):
        soft_limit = team_limits.get(team, DEFAULT_TEAM_SOFT_LIMIT)
        ranked = sorted(entries, key=lambda item: (-item.score, item.updated_days_ago, item.number))
        team_prs[team] = {
            "open_count": len(ranked),
            "soft_limit": soft_limit,
            "over_soft_limit": len(ranked) >= soft_limit,
            "closest_to_done": [asdict(item) for item in ranked],
        }

    stale_drafts.sort(key=lambda row: (-row["idle_days"], row["number"]))
    stale_issues.sort(key=lambda row: (-row["idle_days"], row["number"]))
    unparented.sort(key=lambda row: row["number"])
    inbox_items.sort(key=lambda row: (-row["age_days"], row["number"]))
    incomplete_goals.sort(key=lambda rec: rec.number)

    return HygieneReport(
        generated_at=ref_now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        unparented_issues=unparented,
        inbox_items=inbox_items,
        parents_near_limit=parents_near_limit,
        closed_parents_with_open_children=closed_parents,
        incomplete_goals=incomplete_goals,
        stale_issues=stale_issues,
        team_prs=team_prs,
        stale_drafts=stale_drafts,
        goal_governance=goal_records,
        extra_sections=list(extra_sections),
    )


def render_markdown(report: HygieneReport) -> str:
    """Render the deterministic Markdown report suitable for in-place editing."""
    lines = [
        REPORT_MARKER,
        "# Nightly Backlog & PR Hygiene Report",
        "",
        f"Updated: `{report.generated_at}` (deterministic code report — no issues or PRs modified).",
        "",
        f"## Unparented issues ({len(report.unparented_issues)})",
    ]
    if report.unparented_issues:
        lines += [f"- #{item['number']} {item['title']}" for item in report.unparented_issues]
    else:
        lines.append("- None.")

    lines += ["", f"## Triage inbox items ({len(report.inbox_items)})"]
    if report.inbox_items:
        lines += [
            f"- #{item['number']} {item['title']} (inbox #{item['inbox']}, {item['age_days']}d)"
            for item in report.inbox_items
        ]
    else:
        lines.append("- None.")

    lines += [
        "",
        f"## Parents nearing {GITHUB_SUB_ISSUE_LIMIT}-sub-issue ceiling ({len(report.parents_near_limit)})",
    ]
    if report.parents_near_limit:
        lines += [
            f"- #{item['number']} {item['title']} — **{item['total']}/{GITHUB_SUB_ISSUE_LIMIT} total** "
            f"({item['open']} open, {item['closed']} closed)"
            for item in report.parents_near_limit
        ]
    else:
        lines.append("- None.")

    lines += [
        "",
        f"## Closed parents with open children ({len(report.closed_parents_with_open_children)})",
    ]
    if report.closed_parents_with_open_children:
        for item in report.closed_parents_with_open_children:
            kids = ", ".join(f"#{n}" for n in item["open_children"])
            lines.append(f"- #{item['number']} {item['title']} -> open children: {kids}")
    else:
        lines.append("- None.")

    lines += [
        "",
        f"## Goals missing measure/end or Promises missing limit/measurement ({len(report.incomplete_goals)})",
    ]
    if report.incomplete_goals:
        for rec in report.incomplete_goals:
            missing = ", ".join(rec.missing)
            lines.append(f"- #{rec.number} [{rec.kind}] {rec.title} — missing: {missing}")
    else:
        lines.append("- None.")

    lines += [
        "",
        f"## Stale issues — propose to close ({len(report.stale_issues)})",
    ]
    if report.stale_issues:
        lines += [
            f"- #{item['number']} {item['title']} ({item['idle_days']}d untouched — propose close with reason; data-loss/privacy/security bugs exempt)"
            for item in report.stale_issues
        ]
    else:
        lines.append("- None.")

    lines += ["", "## Open PRs per team (soft WIP — closest to done first)"]
    if report.team_prs:
        for team, info in report.team_prs.items():
            status = " **over soft limit**" if info["over_soft_limit"] else ""
            lines.append(
                f"### Team `{team}`: {info['open_count']}/{info['soft_limit']} open{status}"
            )
            if info["closest_to_done"]:
                for pr in info["closest_to_done"]:
                    blockers = ", ".join(pr["blockers"])
                    draft_tag = " [draft]" if pr["is_draft"] else ""
                    lines.append(
                        f"- #{pr['number']}{draft_tag} {pr['title']} — held by: {blockers}"
                    )
            else:
                lines.append("- No open PRs.")
    else:
        lines.append("- No open PRs.")

    lines += [
        "",
        f"## Stale draft PRs — reminder only, never auto-closed ({len(report.stale_drafts)})",
    ]
    if report.stale_drafts:
        for draft in report.stale_drafts:
            branch = f", branch `{draft['head_ref']}`" if draft["head_ref"] else ""
            lines.append(
                f"- #{draft['number']} {draft['title']} ({draft['idle_days']}d unmoved{branch}) — "
                "finish or close draft (keep linked issue and branch intact)"
            )
    else:
        lines.append("- None.")

    for heading, body_lines in report.extra_sections:
        lines += ["", f"## {heading}", *(body_lines or ["- None."])]

    return "\n".join(lines) + "\n"


def _gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


_ISSUES_GRAPHQL = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    issues(first: 100, after: $cursor, orderBy: {field: UPDATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number
        title
        body
        state
        updatedAt
        issueType { name }
        labels(first: 20) { nodes { name } }
        assignees(first: 5) { nodes { login } }
        parent { number }
        subIssuesSummary { total completed }
      }
    }
  }
}
"""

_PRS_GRAPHQL = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequests(first: 100, after: $cursor, states: [OPEN], orderBy: {field: UPDATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number
        title
        state
        isDraft
        updatedAt
        mergeable
        reviewDecision
        headRefName
        labels(first: 20) { nodes { name } }
        commits(last: 1) {
          nodes {
            commit {
              statusCheckRollup { state }
            }
          }
        }
      }
    }
  }
}
"""


def fetch_snapshot(runner: Any = _gh) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetch issues and open PRs from GitHub GraphQL via `gh api graphql`."""
    issues: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        args = [
            "api",
            "graphql",
            "-F",
            "owner={owner}",
            "-F",
            "name={repo}",
            "-f",
            f"query={_ISSUES_GRAPHQL}",
        ]
        if cursor:
            args += ["-f", f"cursor={cursor}"]
        data = json.loads(runner(*args))
        conn = data["data"]["repository"]["issues"]
        for node in conn["nodes"]:
            summary = node.get("subIssuesSummary") or {}
            issues.append(
                {
                    "number": node["number"],
                    "title": node.get("title") or "",
                    "body": node.get("body") or "",
                    "state": node.get("state") or "OPEN",
                    "updated_at": node.get("updatedAt") or "",
                    "issue_type": (node.get("issueType") or {}).get("name"),
                    "labels": [n["name"] for n in (node.get("labels") or {}).get("nodes") or []],
                    "assignees": [
                        n["login"] for n in (node.get("assignees") or {}).get("nodes") or []
                    ],
                    "parent_number": (node.get("parent") or {}).get("number"),
                    "sub_issues_total": int(summary.get("total") or 0),
                    "sub_issues_completed": int(summary.get("completed") or 0),
                }
            )
        if not conn["pageInfo"]["hasNextPage"]:
            break
        cursor = conn["pageInfo"]["endCursor"]

    prs: list[dict[str, Any]] = []
    cursor = None
    while True:
        args = [
            "api",
            "graphql",
            "-F",
            "owner={owner}",
            "-F",
            "name={repo}",
            "-f",
            f"query={_PRS_GRAPHQL}",
        ]
        if cursor:
            args += ["-f", f"cursor={cursor}"]
        data = json.loads(runner(*args))
        conn = data["data"]["repository"]["pullRequests"]
        for node in conn["nodes"]:
            commits = (node.get("commits") or {}).get("nodes") or []
            rollup = (commits[0]["commit"].get("statusCheckRollup") or {}) if commits else {}
            prs.append(
                {
                    "number": node["number"],
                    "title": node.get("title") or "",
                    "state": node.get("state") or "OPEN",
                    "is_draft": bool(node.get("isDraft")),
                    "updated_at": node.get("updatedAt") or "",
                    "mergeable": node.get("mergeable") or "UNKNOWN",
                    "review_decision": node.get("reviewDecision") or "",
                    "checks_state": rollup.get("state") or "UNKNOWN",
                    "head_ref": node.get("headRefName") or "",
                    "labels": [n["name"] for n in (node.get("labels") or {}).get("nodes") or []],
                }
            )
        if not conn["pageInfo"]["hasNextPage"]:
            break
        cursor = conn["pageInfo"]["endCursor"]

    return issues, prs


def update_report_issue(issue_number: int, markdown: str, runner: Any = _gh) -> None:
    """Edit the designated report issue body in place."""
    runner(
        "api",
        "-X",
        "PATCH",
        f"{REPO}/issues/{issue_number}",
        "-f",
        f"body={markdown}",
        "--silent",
    )


def load_settings() -> dict[str, Any]:
    try:
        toplevel()
    except Refused:
        return dict(HYGIENE_DEFAULTS)
    _, loop = project()
    return hygiene_settings(loop)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--issue", type=int, help="issue number to update in place with the report")
    parser.add_argument("--out", type=Path, help="write rendered markdown to a file")
    parser.add_argument("--json", action="store_true", dest="as_json", help="emit JSON report")
    parser.add_argument("--now", help="override current UTC timestamp (ISO 8601) for determinism")
    args = parser.parse_args(argv)

    cfg = load_settings()
    now = _parse_iso(args.now) if args.now else None
    issues, prs = fetch_snapshot()
    report = analyze(issues, prs, cfg, now=now)

    if args.as_json:
        print(json.dumps(asdict(report), indent=2))
        return 0

    rendered = render_markdown(report)
    target_issue = args.issue if args.issue is not None else cfg.get("report_issue")
    if target_issue is not None:
        update_report_issue(int(target_issue), rendered)
    if args.out is not None:
        args.out.write_text(rendered, encoding="utf-8")
    if target_issue is None and args.out is None:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
