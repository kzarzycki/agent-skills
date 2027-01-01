"""Unit tests for #5781 Goal & Standing Promise charter parsing, measurement states, and wakes."""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from approvals_harness import approvals

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "gatekeeper" / "scripts"
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location("hygiene_report", SCRIPTS / "hygiene_report.py")
assert SPEC and SPEC.loader
hr = importlib.util.module_from_spec(SPEC)
sys.modules["hygiene_report"] = hr
SPEC.loader.exec_module(hr)

NOW = datetime(2027, 1, 15, 12, 0, tzinfo=UTC)
FRESH_TS = "2027-01-15T10:00:00Z"  # 2h old
STALE_TS = "2027-01-10T10:00:00Z"  # 122h old (> 48h default)


def _promise_issue(
    number: int = 100,
    *,
    owner_line: str = "Owner team: reliability",
    limit_line: str = "Limit: <= 200ms",
    near_line: str = "Near-limit: 160ms",
    freshness_line: str = "",
    ratchet_line: str = "Ratchet: kept",
    labels: list[str] | None = None,
) -> dict:
    body_lines = [
        owner_line,
        "Outcome: API stays fast under peak load",
        "Measure: p95 latency from production synthetic probe",
        limit_line,
        near_line,
        "Autonomous scope: tune caching and queries; escalate schema drops",
        ratchet_line,
    ]
    if freshness_line:
        body_lines.append(freshness_line)
    return {
        "number": number,
        "title": "Standing Promise: API p95 latency",
        "body": "\n".join(line for line in body_lines if line),
        "state": "OPEN",
        "updated_at": FRESH_TS,
        "labels": labels if labels is not None else ["kind:promise"],
        "parent_number": None,
        "sub_issues_total": 0,
        "sub_issues_completed": 0,
    }


def test_parse_goal_charter_extracts_all_fields_and_unowned_markers() -> None:
    issue = _promise_issue(freshness_line="Freshness: 24h")
    charter = hr.parse_goal_charter(issue, "promise")
    assert charter.issue_number == 100
    assert charter.owner == "reliability"
    assert charter.outcome == "API stays fast under peak load"
    assert "p95 latency" in (charter.measure or "")
    assert charter.limit == "<= 200ms"
    assert charter.near_limit == "160ms"
    assert "tune caching" in (charter.autonomous_scope or "")
    assert charter.ratchet_state == "kept"
    assert charter.freshness_hours == 24.0

    # Label fallback when body omits Owner team
    lbl_issue = _promise_issue(owner_line="", labels=["kind:promise", "team:platform"])
    assert hr.parse_goal_charter(lbl_issue, "promise").owner == "platform"

    # Explicit unowned markers normalize to None
    for marker in ("Owner team: none", "Owner team: TBD", "Owner team: unowned", "Owner team: -"):
        assert hr.parse_goal_charter(_promise_issue(owner_line=marker), "promise").owner is None


def test_parse_threshold_and_freshness_hours() -> None:
    assert hr.parse_threshold("<= 200ms") == ("<=", 200.0)
    assert hr.parse_threshold("< 5%") == ("<", 5.0)
    assert hr.parse_threshold(">= 99.5%") == (">=", 99.5)
    assert hr.parse_threshold("> 90") == (">", 90.0)
    assert hr.parse_threshold("max 1,500") == ("<=", 1500.0)
    assert hr.parse_threshold("at least 95%") == (">=", 95.0)
    assert hr.parse_threshold("below 10") == ("<", 10.0)
    assert hr.parse_threshold("over 50") == (">", 50.0)
    assert hr.parse_threshold("160ms", default_op="<=") == ("<=", 160.0)
    assert hr.parse_threshold("no numbers here") is None
    assert hr.parse_threshold(None) is None

    assert hr.parse_freshness_hours("24h") == 24.0
    assert hr.parse_freshness_hours("7d") == 168.0
    assert hr.parse_freshness_hours("90m") == 1.5
    assert hr.parse_freshness_hours("0h") is None
    assert hr.parse_freshness_hours("none") is None


@pytest.mark.parametrize(
    "limit_line,near_line,value,expected",
    [
        # Upper-bound <= (lower is better)
        ("Limit: <= 200ms", "Near-limit: 160ms", 120.0, "green"),
        ("Limit: <= 200ms", "Near-limit: 160ms", 159.9, "green"),
        ("Limit: <= 200ms", "Near-limit: 160ms", 160.0, "near-limit"),
        ("Limit: <= 200ms", "Near-limit: 160ms", 200.0, "near-limit"),
        ("Limit: <= 200ms", "Near-limit: 160ms", 200.1, "red"),
        # Strict upper-bound <
        ("Limit: < 5%", "Near-limit: 4%", 3.9, "green"),
        ("Limit: < 5%", "Near-limit: 4%", 4.0, "near-limit"),
        ("Limit: < 5%", "Near-limit: 4%", 5.0, "red"),
        # Lower-bound >= (higher is better)
        ("Limit: >= 99.0%", "Near-limit: 99.5%", 99.9, "green"),
        ("Limit: >= 99.0%", "Near-limit: 99.5%", 99.5, "near-limit"),
        ("Limit: >= 99.0%", "Near-limit: 99.5%", 99.0, "near-limit"),
        ("Limit: >= 99.0%", "Near-limit: 99.5%", 98.9, "red"),
        # Strict lower-bound >
        ("Limit: > 90", "Near-limit: 92", 95.0, "green"),
        ("Limit: > 90", "Near-limit: 92", 92.0, "near-limit"),
        ("Limit: > 90", "Near-limit: 92", 90.0, "red"),
        # No Near-limit declared: goes straight from green to red
        ("Limit: <= 100", "", 100.0, "green"),
        ("Limit: <= 100", "", 101.0, "red"),
    ],
)
def test_classify_measurement_green_near_limit_and_red(
    limit_line: str, near_line: str, value: float, expected: str
) -> None:
    charter = hr.parse_goal_charter(
        _promise_issue(limit_line=limit_line, near_line=near_line), "promise"
    )
    state, reason = hr.classify_measurement(
        charter,
        {"value": value, "measured_at": FRESH_TS, "real": True, "ok": True},
        now=NOW,
    )
    assert state == expected
    assert reason


@pytest.mark.parametrize(
    "reading,expected_substr",
    [
        (None, "missing"),
        ({"check_missing": True, "value": 10, "measured_at": FRESH_TS}, "missing"),
        ({"value": 10, "measured_at": FRESH_TS, "fake_only": True}, "fake-only"),
        ({"value": 10, "measured_at": FRESH_TS, "real": False}, "fake-only"),
        ({"value": 10, "measured_at": STALE_TS, "real": True}, "stale"),
        ({"value": 10, "measured_at": FRESH_TS, "ok": False}, "errored"),
        ({"value": 10, "measured_at": FRESH_TS, "error": "runner exited 2"}, "runner exited 2"),
        ({"value": None, "measured_at": FRESH_TS, "real": True}, "missing"),
        ({"value": True, "measured_at": FRESH_TS, "real": True}, "missing"),
        ({"value": float("nan"), "measured_at": FRESH_TS, "real": True}, "missing"),
        ({"value": 10, "measured_at": "", "real": True}, "timestamp"),
    ],
)
def test_classify_measurement_unknown_is_never_green(
    reading: dict | None, expected_substr: str
) -> None:
    charter = hr.parse_goal_charter(_promise_issue(), "promise")
    state, reason = hr.classify_measurement(charter, reading, now=NOW)
    assert state == "unknown"
    assert state != "green"
    assert expected_substr in reason.lower()


def test_classify_measurement_respects_issue_and_reading_freshness_windows() -> None:
    # 6h old reading: green under 24h issue freshness, unknown under 4h reading freshness
    ts_6h = "2027-01-15T06:00:00Z"
    charter = hr.parse_goal_charter(_promise_issue(freshness_line="Freshness: 24h"), "promise")
    state_ok, _ = hr.classify_measurement(
        charter, {"value": 100, "measured_at": ts_6h, "real": True}, now=NOW
    )
    assert state_ok == "green"

    state_stale_override, reason = hr.classify_measurement(
        charter,
        {"value": 100, "measured_at": ts_6h, "real": True, "freshness_hours": 4},
        now=NOW,
    )
    assert state_stale_override == "unknown"
    assert "stale" in reason

    # Unparseable limit on issue -> unknown (never green)
    bad_charter = hr.parse_goal_charter(_promise_issue(limit_line="Limit: fast enough"), "promise")
    state_no_limit, reason_no_limit = hr.classify_measurement(
        bad_charter, {"value": 10, "measured_at": FRESH_TS, "real": True}, now=NOW
    )
    assert state_no_limit == "unknown"
    assert "limit" in reason_no_limit


def test_nightly_report_surfaces_unowned_and_four_distinct_states() -> None:
    issues = [
        _promise_issue(101, owner_line="Owner team: alpha"),  # green
        _promise_issue(102, owner_line="Owner team: beta"),  # near-limit
        _promise_issue(103, owner_line="Owner team: gamma"),  # red
        _promise_issue(104, owner_line="Owner team: delta"),  # unknown (fake-only)
        _promise_issue(105, owner_line="Owner team: none"),  # unowned + unknown
    ]
    measurements = {
        101: {"value": 100, "measured_at": FRESH_TS, "real": True},
        102: {"value": 175, "measured_at": FRESH_TS, "real": True},
        103: {"value": 250, "measured_at": FRESH_TS, "real": True},
        104: {"value": 50, "measured_at": FRESH_TS, "fake_only": True},
    }
    report = hr.analyze(issues, [], approvals.HYGIENE_DEFAULTS, now=NOW, measurements=measurements)

    states = {rec.number: (rec.owner, rec.measurement_state) for rec in report.goal_governance}
    assert states == {
        101: ("alpha", "green"),
        102: ("beta", "near-limit"),
        103: ("gamma", "red"),
        104: ("delta", "unknown"),
        105: (None, "unknown"),
    }
    assert [rec.number for rec in report.unowned_goals] == [105]

    md = hr.render_markdown(report)
    assert "## Goals & Standing Promises — ownership & measurement state (5)" in md
    assert "**unowned / nobody holds this**" in md
    assert "state: **green**" in md
    assert "state: **near-limit**" in md
    assert "state: **red**" in md
    assert "state: **unknown**" in md
    assert "`unknown` is never treated as `green`" in md


def test_wake_mechanism_messages_owning_teams_skips_green_and_restarts_missing_sessions() -> None:
    issues = [
        _promise_issue(101, owner_line="Owner team: alpha"),  # green -> no wake
        _promise_issue(102, owner_line="Owner team: beta"),  # near-limit -> wake (live)
        _promise_issue(
            103, owner_line="Owner team: gamma"
        ),  # red -> wake (session gone -> restart)
        _promise_issue(
            104, owner_line="Owner team: delta"
        ),  # unknown -> wake (send fails -> restart)
        _promise_issue(105, owner_line="Owner team: none"),  # unowned -> no wake
        _promise_issue(
            106, owner_line="Owner team: beta"
        ),  # red -> consolidated into beta's 1 message
    ]
    measurements = {
        101: {"value": 100, "measured_at": FRESH_TS, "real": True},
        102: {"value": 175, "measured_at": FRESH_TS, "real": True},
        103: {"value": 250, "measured_at": FRESH_TS, "real": True},
        104: {"value": 50, "measured_at": FRESH_TS, "fake_only": True},
        106: {"value": 300, "measured_at": FRESH_TS, "real": True},
    }
    report = hr.analyze(issues, [], approvals.HYGIENE_DEFAULTS, now=NOW, measurements=measurements)

    sessions = {"alpha": "sess-alpha", "beta": "sess-beta", "delta": "sess-dead"}
    sent: list[tuple[str, str]] = []
    restarts: list[tuple[str, tuple[int, ...], str]] = []

    def send_msg(session_id: str, msg: str) -> bool:
        if session_id == "sess-dead":
            return False
        sent.append((session_id, msg))
        return True

    results = hr.dispatch_wakes(
        report.goal_governance,
        resolve_session=lambda team: sessions.get(team),
        send_message=send_msg,
        request_restart=lambda team, nums, msg: restarts.append((team, nums, msg)),
    )

    # alpha (green) and #105 (unowned) are NOT woken
    assert [r.team for r in results] == ["beta", "delta", "gamma"]
    # beta gets exactly ONE message covering both #102 (near-limit) and #106 (red)
    assert len(sent) == 1
    assert sent[0][0] == "sess-beta"
    assert "#102" in sent[0][1] and "#106" in sent[0][1]
    assert results[0].action == "messaged"
    assert results[0].issue_numbers == (102, 106)

    # delta (send failed) and gamma (session missing) trigger coordinator restart from issue alone
    assert [(t, nums) for t, nums, _ in restarts] == [("delta", (104,)), ("gamma", (103,))]
    assert "build or fix the real measurement" in restarts[0][2]
    assert results[1].action == "restart_requested"
    assert results[2].action == "restart_requested"


def test_cli_measurements_and_wake_plan_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    mpath = tmp_path / "measurements.json"
    mpath.write_text(
        json.dumps(
            {
                "101": {"value": 100, "measured_at": FRESH_TS, "real": True},
                "102": {"value": 250, "measured_at": FRESH_TS, "real": True},
            }
        ),
        encoding="utf-8",
    )
    issues = [
        _promise_issue(101, owner_line="Owner team: alpha"),
        _promise_issue(102, owner_line="Owner team: beta"),
    ]
    monkeypatch.setattr(hr, "load_settings", lambda: dict(approvals.HYGIENE_DEFAULTS))
    monkeypatch.setattr(hr, "fetch_snapshot", lambda: (issues, []))

    rc = hr.main(
        ["--json", "--now", "2027-01-15T12:00:00Z", "--measurements", str(mpath), "--wake-plan"]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["wakes"]) == 1
    assert payload["wakes"][0]["team"] == "beta"
    assert payload["wakes"][0]["issue_numbers"] == [102]
