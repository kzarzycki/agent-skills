"""Unit tests for chief-of-staff team_brief.py and Goal/Standing Promise team docs (#5781)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "chief-of-staff" / "skills" / "chief-of-staff" / "scripts"
SPEC = importlib.util.spec_from_file_location("team_brief", SCRIPTS / "team_brief.py")
assert SPEC and SPEC.loader
tb = importlib.util.module_from_spec(SPEC)
sys.modules["team_brief"] = tb
SPEC.loader.exec_module(tb)


def test_parse_team_charter_from_promise_and_goal_issues() -> None:
    promise_issue = {
        "number": 42,
        "title": "Standing Promise: CI build time",
        "html_url": "https://github.com/example/repo/issues/42",
        "labels": [{"name": "kind:promise"}],
        "body": (
            "- **Owner team:** `build-speed`\n"
            "- **Outcome:** PR checks finish fast enough to keep developers in flow\n"
            "- **Measure:** p95 required-check duration over the last 7 days\n"
            "- **Limit:** <= 10m\n"
            "- **Near-limit:** 8m\n"
            "- **Ratchet:** kept\n"
            "- **Decision boundary:** optimize workflows and caching; escalate runner spend\n"
        ),
    }
    charter = tb.parse_team_charter(promise_issue)
    assert charter.kind == "promise"
    assert charter.owner_team == "build-speed"
    assert "PR checks finish fast" in (charter.outcome or "")
    assert "p95 required-check" in (charter.measure or "")
    assert charter.limit == "<= 10m"
    assert charter.near_limit == "8m"
    assert charter.ratchet_state == "kept"
    assert "optimize workflows" in (charter.autonomous_scope or "")
    assert tb.validate_charter(charter) == []

    goal_issue = {
        "number": 55,
        "title": "Goal: ship offline sync",
        "labels": ["kind:goal", "team:sync"],
        "body": (
            "Outcome: edits sync cleanly after reconnect\n"
            "Measure: 0 data-loss failures across 500 reconnect replays\n"
            "End: automated replay suite green on main for 7 days and handed to reliability promise\n"
            "Ratchet: target\n"
            "Autonomous scope: implement conflict resolution; escalate storage format breaks\n"
        ),
    }
    g_charter = tb.parse_team_charter(goal_issue)
    assert g_charter.kind == "goal"
    assert g_charter.owner_team == "sync"
    assert g_charter.ratchet_state == "target"
    assert tb.validate_charter(g_charter) == []


def test_validate_charter_flags_missing_fields() -> None:
    incomplete = tb.parse_team_charter(
        {"number": 7, "title": "Vague Promise", "labels": ["kind:promise"], "body": "Keep it fast."}
    )
    assert tb.validate_charter(incomplete) == [
        "Outcome",
        "Measure",
        "Limit",
        "Decision boundary / Autonomous scope",
    ]


def test_lead_state_extraction_and_session_id_guard() -> None:
    comments = [
        {"body": "Some discussion comment."},
        {"body": "## Lead state\n- Current: 180ms\n- In flight: #12"},
        {
            "body": "## Lead state\n- Current: 145ms (green)\n- In flight: none\n- Next 3: tighten to 140ms"
        },
    ]
    latest = tb.extract_lead_state(comments)
    assert latest is not None
    assert "145ms (green)" in latest
    assert not tb.lead_state_has_session_ids(latest)

    assert tb.lead_state_has_session_ids("## Lead state\nResuming from /c/0123456789abcdef")
    assert tb.lead_state_has_session_ids("## Lead state\nsession_id: abcdef123456")
    assert tb.lead_state_has_session_ids(
        "## Lead state\nWorker 12345678-1234-1234-1234-1234567890ab active"
    )
    assert not tb.lead_state_has_session_ids(None)


def test_build_team_brief_single_charter_and_restart_from_issue_alone() -> None:
    issue = {
        "number": 42,
        "title": "Standing Promise: CI build time",
        "labels": ["kind:promise"],
        "body": (
            "Owner team: build-speed\n"
            "Outcome: fast CI\n"
            "Measure: p95 duration\n"
            "Limit: <= 10m\n"
            "Near-limit: 8m\n"
            "Decision boundary: tune cache; escalate paid runners\n"
        ),
    }
    charter = tb.parse_team_charter(issue)
    brief = tb.build_team_brief(
        charter,
        repo="example/repo",
        wake_reason="Nightly wake: #42 state `unknown` (stale measurement)",
        lead_state="## Lead state\n- Current: unknown\n- Next 3: fix nightly probe",
        restart=True,
    )
    assert "https://github.com/example/repo/issues/42" in brief
    assert "no second charter file" in brief.lower()
    assert "restarted from the issue alone" in brief.lower()
    assert "unknown` is never `green`" in brief
    assert "sleep (zero token cost) while `green`" in brief
    assert "## Lead state" in brief
    assert "fix nightly probe" in brief
    assert "no session IDs" in brief


def test_cli_from_json_and_comments_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    issue_path = tmp_path / "issue.json"
    comments_path = tmp_path / "comments.json"
    issue_path.write_text(
        json.dumps(
            {
                "number": 88,
                "title": "Goal: zero-flake suite",
                "labels": ["kind:goal"],
                "body": (
                    "Owner team: quality\n"
                    "Outcome: deterministic CI\n"
                    "Measure: flake rate < 0.5%\n"
                    "End: 14 consecutive days under 0.5% with recurring check\n"
                    "Decision boundary: fix tests; escalate skipping coverage\n"
                ),
            }
        ),
        encoding="utf-8",
    )
    comments_path.write_text(
        json.dumps([{"body": "## Lead state\n- Current: 1.2%\n- Next 3: fix test_timeout"}]),
        encoding="utf-8",
    )
    rc = tb.main(
        [
            "--from-json",
            str(issue_path),
            "--comments-json",
            str(comments_path),
            "--repo",
            "example/repo",
            "--restart",
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["charter"]["owner_team"] == "quality"
    assert payload["missing"] == []
    assert payload["has_lead_state"] is True
    assert payload["lead_state_has_session_ids"] is False
    assert "Goal team" in payload["brief"]
    assert (
        "hands ownership" in payload["brief"]
        or "hand off ongoing check ownership" in payload["brief"]
    )


def test_pack_docs_cover_goal_promise_teams_and_operational_mechanics() -> None:
    cos_doc = (
        ROOT
        / "chief-of-staff"
        / "skills"
        / "chief-of-staff"
        / "references"
        / "goal-promise-teams.md"
    ).read_text(encoding="utf-8")
    for phrase in (
        "single charter",
        "unowned",
        "unknown",
        "never treated as `green`",
        "Outcome ratchet",
        "Never loosen a limit",
        "## Lead state",
        "No session IDs",
        "measure -> worst miss -> fix -> merge -> measure",
        "Turn-ending & wakeup discipline",
        "One queue owner",
        "Narrow 4-trigger escalation boundary",
        "Bounded auto-heal",
    ):
        assert phrase.lower() in cos_doc.lower(), f"missing {phrase!r} in goal-promise-teams.md"

    hygiene_doc = (
        ROOT / "loop" / "skills" / "engineering-loop" / "references" / "hygiene-routine.md"
    ).read_text(encoding="utf-8")
    assert "Goal & Standing Promise teams (#5781)" in hygiene_doc
    assert "unknown" in hygiene_doc
