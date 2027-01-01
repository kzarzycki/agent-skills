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

    # Explicit unowned markers normalize to None (F7)
    for marker in (
        "Owner team: none",
        "Owner team: TBD",
        "Owner team: unowned",
        "Owner team: -",
        "Owner team: unowned / nobody holds this",
        "Owner team: _No response_",
        "Owner team: nobody holds this",
        "Owner team: TBD (pick one)",
    ):
        assert hr.parse_goal_charter(_promise_issue(owner_line=marker), "promise").owner is None

    # Heading-style multi-line field preserves all lines (F9)
    multiline = _promise_issue()
    multiline["body"] = (
        "Owner team: alpha\n"
        "Outcome: fast\n"
        "Measure: probe\n"
        "Limit: <= 200ms\n"
        "## Decision boundary\n"
        "- Alone: tune caches\n"
        "- Escalate: schema drops\n"
    )
    ml_charter = hr.parse_goal_charter(multiline, "promise")
    assert "tune caches" in (ml_charter.autonomous_scope or "")
    assert "schema drops" in (ml_charter.autonomous_scope or "")


def test_parse_threshold_and_freshness_hours() -> None:
    assert hr.parse_threshold("<= 200ms") == ("<=", 200.0)
    assert hr.parse_threshold("≤ 200ms") == ("<=", 200.0)
    assert hr.parse_threshold("< 5%") == ("<", 5.0)
    assert hr.parse_threshold(">= 99.5%") == (">=", 99.5)
    assert hr.parse_threshold("≥ 99.5%") == (">=", 99.5)
    assert hr.parse_threshold("> 90") == (">", 90.0)
    assert hr.parse_threshold("max 1,500") == ("<=", 1500.0)
    assert hr.parse_threshold("at least 95%") == (">=", 95.0)
    assert hr.parse_threshold("minimum 99.5%") == (">=", 99.5)
    assert hr.parse_threshold("no less than 99.5%") == (">=", 99.5)
    assert hr.parse_threshold("99.5% or higher") == (">=", 99.5)
    assert hr.parse_threshold("below 10") == ("<", 10.0)
    assert hr.parse_threshold("over 50") == (">", 50.0)
    # Metric prefixes before operator must NOT steal the number (F3)
    assert hr.parse_threshold("p99 availability >= 99.9%") == (">=", 99.9)
    assert hr.parse_threshold("p95 <= 200ms") == ("<=", 200.0)
    # Bare number without operator requires explicit default_op (Near-limit only)
    assert hr.parse_threshold("99.5% uptime") is None
    assert hr.parse_threshold("160ms", default_op="<=") == ("<=", 160.0)
    assert hr.parse_threshold("p95 160ms", default_op="<=") == ("<=", 160.0)
    # Ambiguous multiple thresholds -> None
    assert hr.parse_threshold(">= 90 and <= 100") is None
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
        # Metric prefix + unicode operators (F3)
        ("Limit: p95 <= 200ms", "Near-limit: p95 160ms", 120.0, "green"),
        ("Limit: p99 availability >= 99.9%", "", 50.0, "red"),
        ("Limit: ≥ 99.5%", "", 80.0, "red"),
        ("Limit: 99.5% or higher", "", 80.0, "red"),
        ("Limit: minimum 99.5%", "", 80.0, "red"),
        ("Limit: no less than 99.5%", "", 80.0, "red"),
        ("Limit: 99.5% uptime", "", 80.0, "unknown"),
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
        # Unparseable Near-limit never silently becomes green (F4)
        ("Limit: <= 200ms", "Near-limit: soon", 199.0, "unknown"),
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


def test_missing_limit_never_falls_back_to_measure_prose() -> None:
    # F3: missing Limit with numbers in Measure stays unknown (never invents limit from Measure)
    promise = _promise_issue(limit_line="")
    charter = hr.parse_goal_charter(promise, "promise")
    state, reason = hr.classify_measurement(
        charter, {"value": 50, "measured_at": FRESH_TS, "real": True}, now=NOW
    )
    assert state == "unknown"
    assert "limit" in reason

    goal = {
        "number": 200,
        "title": "Goal: growth",
        "state": "OPEN",
        "updated_at": FRESH_TS,
        "labels": ["kind:goal"],
        "body": "Owner team: growth\nOutcome: grow\nMeasure: 1000 weekly active users\nEnd: Q2\n",
    }
    g_charter = hr.parse_goal_charter(goal, "goal")
    g_state, _ = hr.classify_measurement(
        g_charter, {"value": 5, "measured_at": FRESH_TS, "real": True}, now=NOW
    )
    assert g_state == "unknown"

    # Even if Measure prose contains an explicit operator + number, missing Limit stays unknown
    op_in_measure = _promise_issue(limit_line="")
    op_in_measure["body"] = (
        "Owner team: reliability\nOutcome: reliable\nMeasure: error rate < 1% in production\n"
    )
    op_charter = hr.parse_goal_charter(op_in_measure, "promise")
    op_state, _ = hr.classify_measurement(
        op_charter, {"value": 0.1, "measured_at": FRESH_TS, "real": True}, now=NOW
    )
    assert op_state == "unknown"


@pytest.mark.parametrize(
    "reading,expected_substr",
    [
        (None, "missing"),
        ([10], "invalid"),
        ({"check_missing": True, "value": 10, "measured_at": FRESH_TS, "real": True}, "missing"),
        ({"value": 10, "measured_at": FRESH_TS, "fake_only": True}, "fake-only"),
        ({"value": 10, "measured_at": FRESH_TS, "fake_only": "true", "real": True}, "boolean"),
        ({"value": 10, "measured_at": FRESH_TS, "real": False}, "fake-only"),
        ({"value": 10, "measured_at": FRESH_TS}, "unproven"),
        ({"value": 10, "measured_at": FRESH_TS, "real": "true"}, "boolean"),
        ({"value": 10, "measured_at": STALE_TS, "real": True}, "stale"),
        ({"value": 10, "measured_at": "2099-01-01T00:00:00Z", "real": True}, "future"),
        ({"value": 10, "measured_at": FRESH_TS, "ok": False, "real": True}, "errored"),
        (
            {"value": 10, "measured_at": FRESH_TS, "error": "runner exited 2", "real": True},
            "runner exited 2",
        ),
        ({"value": None, "measured_at": FRESH_TS, "real": True}, "missing"),
        ({"value": True, "measured_at": FRESH_TS, "real": True}, "missing"),
        ({"value": float("nan"), "measured_at": FRESH_TS, "real": True}, "missing"),
        ({"value": 10, "measured_at": "", "real": True}, "timestamp"),
    ],
)
def test_classify_measurement_unknown_is_never_green(reading: object, expected_substr: str) -> None:
    charter = hr.parse_goal_charter(_promise_issue(), "promise")
    state, reason = hr.classify_measurement(charter, reading, now=NOW)  # type: ignore[arg-type]
    assert state == "unknown"
    assert state != "green"
    assert expected_substr in reason.lower()


def test_classify_measurement_respects_issue_and_reading_freshness_windows() -> None:
    # 6h old reading: green under 24h issue freshness, unknown under 4h reading freshness
    ts_6h = "2027-01-15T06:00:00Z"
    ts_30h = "2027-01-14T06:00:00Z"  # 30h old: green under 48h default, stale under 24h issue limit
    charter = hr.parse_goal_charter(_promise_issue(freshness_line="Freshness: 24h"), "promise")
    state_ok, _ = hr.classify_measurement(
        charter, {"value": 100, "measured_at": ts_6h, "real": True}, now=NOW
    )
    assert state_ok == "green"

    # Kills issue-freshness mutant: 30h is > 24h issue window even though < 48h default
    state_issue_stale, reason_issue_stale = hr.classify_measurement(
        charter, {"value": 100, "measured_at": ts_30h, "real": True}, now=NOW
    )
    assert state_issue_stale == "unknown"
    assert "stale" in reason_issue_stale

    # Reading may tighten freshness (4h < 24h)
    state_stale_override, reason = hr.classify_measurement(
        charter,
        {"value": 100, "measured_at": ts_6h, "real": True, "freshness_hours": 4},
        now=NOW,
    )
    assert state_stale_override == "unknown"
    assert "stale" in reason

    # Reading MUST NOT loosen issue freshness (F4)
    state_looser, reason_looser = hr.classify_measurement(
        charter,
        {
            "value": 100,
            "measured_at": "2027-01-06T10:00:00Z",
            "real": True,
            "freshness_hours": 9999,
        },
        now=NOW,
    )
    assert state_looser == "unknown"
    assert "loosens" in reason_looser

    # Unparseable limit on issue -> unknown (never green)
    bad_charter = hr.parse_goal_charter(_promise_issue(limit_line="Limit: fast enough"), "promise")
    state_no_limit, reason_no_limit = hr.classify_measurement(
        bad_charter, {"value": 10, "measured_at": FRESH_TS, "real": True}, now=NOW
    )
    assert state_no_limit == "unknown"
    assert "limit" in reason_no_limit


def test_evaluate_goal_governance_rejects_invalid_evaluator_state() -> None:
    # Kills invalid-state mutant (F12)
    rec = hr.evaluate_goal_governance(
        _promise_issue(), "promise", now=NOW, evaluator=lambda _i, _k: ("alpha", "bogus")
    )
    assert rec.measurement_state == "unknown"
    assert "invalid" in rec.measurement_reason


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
    # Kills reason-in-report mutant (F12)
    assert "breached limit" in md
    assert "fake-only measurement" in md


def test_wake_mechanism_messages_owning_teams_skips_green_and_restarts_missing_sessions() -> None:
    issues = [
        _promise_issue(101, owner_line="Owner team: alpha"),  # green -> no wake
        _promise_issue(102, owner_line="Owner team: Beta"),  # near-limit -> wake (live)
        _promise_issue(
            103, owner_line="Owner team: gamma"
        ),  # red -> wake (session gone -> restart)
        _promise_issue(
            104, owner_line="Owner team: delta"
        ),  # unknown -> wake (send fails -> restart)
        _promise_issue(105, owner_line="Owner team: none"),  # unowned -> no wake
        _promise_issue(
            106, owner_line="Owner team: beta"
        ),  # red -> consolidated case-insensitively into beta's 1 message (F7)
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


def test_cli_measurements_and_wake_plan_json_and_text(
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

    # Text mode --wake-plan prints wake messages to stdout (kills wake-plan-text mutant, F12)
    rc_txt = hr.main(["--now", "2027-01-15T12:00:00Z", "--measurements", str(mpath), "--wake-plan"])
    assert rc_txt == 0
    txt_out = capsys.readouterr().out
    assert "Nightly hygiene wake for team `beta`" in txt_out
    assert "#102" in txt_out


def test_cli_bad_measurements_files_do_not_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # F6: missing, empty, invalid JSON, and bare-number readings never crash the report
    issues = [_promise_issue(1, owner_line="Owner team: alpha")]
    monkeypatch.setattr(hr, "load_settings", lambda: dict(approvals.HYGIENE_DEFAULTS))
    monkeypatch.setattr(hr, "fetch_snapshot", lambda: (issues, []))

    empty_file = tmp_path / "empty.json"
    empty_file.write_text("", encoding="utf-8")
    bare_num = tmp_path / "bare.json"
    bare_num.write_text('{"1": 5}', encoding="utf-8")

    for bad_path in (tmp_path / "missing.json", empty_file, bare_num):
        rc = hr.main(["--json", "--now", "2027-01-15T12:00:00Z", "--measurements", str(bad_path)])
        assert rc == 0
        out = json.loads(capsys.readouterr().out)
        assert out["goal_governance"][0]["measurement_state"] == "unknown"


def test_cli_wake_executes_real_sender_and_restart_hooks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # F1: end-to-end CLI invocation with --wake runs real wake and restart commands
    wake_log = tmp_path / "wake.log"
    restart_log = tmp_path / "restart.log"
    wake_script = tmp_path / "wake_hook.py"
    wake_script.write_text(
        f"import json, sys\nopen({str(wake_log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n",
        encoding="utf-8",
    )
    restart_script = tmp_path / "restart_hook.py"
    restart_script.write_text(
        "import json, sys\n"
        f"open({str(restart_log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n",
        encoding="utf-8",
    )
    sessions_file = tmp_path / "sessions.json"
    sessions_file.write_text(json.dumps({"beta": "sess-beta-live"}), encoding="utf-8")
    mpath = tmp_path / "measurements.json"
    mpath.write_text(
        json.dumps(
            {
                "101": {"value": 100, "measured_at": FRESH_TS, "real": True},
                "102": {"value": 250, "measured_at": FRESH_TS, "real": True},
                "103": {"value": 300, "measured_at": FRESH_TS, "real": True},
            }
        ),
        encoding="utf-8",
    )
    issues = [
        _promise_issue(101, owner_line="Owner team: alpha"),  # green
        _promise_issue(102, owner_line="Owner team: beta"),  # red + active session
        _promise_issue(103, owner_line="Owner team: gamma"),  # red + gone session
    ]
    monkeypatch.setattr(hr, "load_settings", lambda: dict(approvals.HYGIENE_DEFAULTS))
    monkeypatch.setattr(hr, "fetch_snapshot", lambda: (issues, []))

    rc = hr.main(
        [
            "--json",
            "--now",
            "2027-01-15T12:00:00Z",
            "--measurements",
            str(mpath),
            "--wake",
            "--team-sessions",
            str(sessions_file),
            "--wake-cmd",
            f"{sys.executable} {wake_script}",
            "--restart-cmd",
            f"{sys.executable} {restart_script}",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert [(r["team"], r["action"]) for r in payload["wake_results"]] == [
        ("beta", "messaged"),
        ("gamma", "restart_requested"),
    ]
    wake_calls = [json.loads(line) for line in wake_log.read_text(encoding="utf-8").splitlines()]
    assert len(wake_calls) == 1
    assert wake_calls[0][0] == "sess-beta-live"
    assert "#102" in wake_calls[0][1]

    restart_calls = [
        json.loads(line) for line in restart_log.read_text(encoding="utf-8").splitlines()
    ]
    assert len(restart_calls) == 1
    assert restart_calls[0][0] == "gamma"
    assert restart_calls[0][1] == "103"


def test_workflows_wire_measurements_file() -> None:
    # F2 & F15: both repo workflow and pack template wire --measurements and --wake
    root = Path(__file__).resolve().parents[2]
    for rel in (
        ".github/workflows/hygiene-report.yml",
        "gatekeeper/skills/gatekeeper/hygiene-report.yml",
    ):
        text = (root / rel).read_text(encoding="utf-8")
        assert "--measurements" in text, f"{rel} must pass --measurements when present"
        assert "--wake" in text, f"{rel} must pass --wake"
        assert ".agents/hygiene-measurements.json" in text


@pytest.mark.parametrize(
    "limit_text,value",
    [
        ("not less than 99.5%", 80.0),
        ("never below 99.5%", 80.0),
        ("does not drop below 99.5%", 80.0),
        ("not more than 200ms", 250.0),
        ("must not go above 200ms", 250.0),
        ("can't go above 200ms", 250.0),
        (">= 10k", 5000.0),
        ("<= 5M", 10.0),
        ("<= 1e-3", 0.5),
        (">= 99,5%", 99.2),
        ("< 1/1000", 0.5),
        ("<!-- e.g. <= 200ms -->", 50.0),
    ],
)
def test_negated_scaled_and_comment_limits_never_classify_green(
    limit_text: str, value: float
) -> None:
    # F3: negated, scaled, scientific, fractional, comma-decimal, or comment-only limits fail closed
    assert hr.parse_threshold(limit_text) is None
    charter = hr.parse_goal_charter(
        _promise_issue(limit_line=f"Limit: {limit_text}", near_line=""), "promise"
    )
    state, _ = hr.classify_measurement(
        charter, {"value": value, "measured_at": FRESH_TS, "real": True}, now=NOW
    )
    assert state == "unknown"


@pytest.mark.parametrize(
    "limit_text",
    [
        "p95 <= 200ms over 7 days",
        "<= 200ms (p95, over 30d)",
        "**<= 200ms**",
        "`<= 200ms`",
    ],
)
def test_symbol_operator_wins_over_time_window_and_markdown(limit_text: str) -> None:
    # F19: symbol operator takes precedence over trailing word operators like `over 7 days`
    assert hr.parse_threshold(limit_text) == ("<=", 200.0)
    charter = hr.parse_goal_charter(
        _promise_issue(limit_line=f"Limit: {limit_text}", near_line=""), "promise"
    )
    green_state, _ = hr.classify_measurement(
        charter, {"value": 120.0, "measured_at": FRESH_TS, "real": True}, now=NOW
    )
    red_state, _ = hr.classify_measurement(
        charter, {"value": 250.0, "measured_at": FRESH_TS, "real": True}, now=NOW
    )
    assert green_state == "green"
    assert red_state == "red"


def test_goal_from_documented_template_evaluates_measure_threshold() -> None:
    # F14: Goal written from the documented template (Measure + End, no Limit) evaluates cleanly
    goal = {
        "number": 9,
        "title": "G",
        "state": "OPEN",
        "updated_at": FRESH_TS,
        "labels": ["kind:goal"],
        "body": (
            "- **Owner team:** `alpha`\n"
            "- **Outcome:** grow weekly usage\n"
            "- **Measure:** weekly active users >= 1000, from the production probe\n"
            "- **End:** measure met\n"
            "- **Decision boundary:** local\n"
        ),
    }
    charter = hr.parse_goal_charter(goal, "goal")
    state_ok, reason_ok = hr.classify_measurement(
        charter, {"value": 1200, "measured_at": FRESH_TS, "real": True}, now=NOW
    )
    assert (state_ok, reason_ok) == ("green", "value 1200 within limit >= 1000")

    state_red, _ = hr.classify_measurement(
        charter, {"value": 800, "measured_at": FRESH_TS, "real": True}, now=NOW
    )
    assert state_red == "red"


def test_heading_owner_ignores_trailing_note_line() -> None:
    # F18: single-value heading fields take only the first non-empty line
    issue = _promise_issue(owner_line="## Owner team\nalpha\n\nSee the roster for members.")
    assert hr.parse_goal_charter(issue, "promise").owner == "alpha"
    assert hr._extract_field_value(issue["body"], hr._OWNER_TEAM_KEYS, multiline=False) == "alpha"
    assert hr._normalize_owner("alpha\nSee the roster for members.") == "alpha"


def test_huge_ints_ambiguous_near_bool_flags_skew_and_non_object_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # F17 + F21 survivors: huge ints, ambiguous near-limit, non-bool flags, 5-min skew, list JSON
    charter = hr.parse_goal_charter(_promise_issue(), "promise")
    for reading, substr in (
        ({"value": 10**400, "measured_at": FRESH_TS, "real": True}, "missing"),
        (
            {"value": 10, "measured_at": FRESH_TS, "real": True, "freshness_hours": 10**400},
            "invalid",
        ),
        ({"value": 10, "measured_at": FRESH_TS, "real": True, "freshness_hours": 0}, "invalid"),
        ({"value": 10, "measured_at": FRESH_TS, "real": True, "freshness_hours": "24h"}, "invalid"),
        ({"value": 10, "measured_at": FRESH_TS, "real": True, "ok": "true"}, "boolean"),
        (
            {"value": 10, "measured_at": FRESH_TS, "real": True, "check_missing": "false"},
            "boolean",
        ),
        # 10 minutes in future (> 300s skew) -> unknown (kills f4-skew)
        ({"value": 10, "measured_at": "2027-01-15T12:10:00Z", "real": True}, "future"),
    ):
        state, reason = hr.classify_measurement(charter, reading, now=NOW)
        assert state == "unknown"
        assert substr in reason.lower()

    # 4 minutes in future (within 300s skew) -> green
    skew_ok, _ = hr.classify_measurement(
        charter, {"value": 10, "measured_at": "2027-01-15T12:04:00Z", "real": True}, now=NOW
    )
    assert skew_ok == "green"

    # Ambiguous Near-limit with two numbers -> None (kills f3-ambiguous-near)
    assert hr.parse_threshold("100 to 160ms", default_op="<=") is None

    # Non-object JSON measurements file -> returns None + warning without crash (kills f6-non-object)
    list_file = tmp_path / "list.json"
    list_file.write_text("[1, 2, 3]", encoding="utf-8")
    loaded, load_err = hr.load_measurements(list_file)
    assert loaded is None and load_err is not None and "JSON object" in load_err
    issues = [_promise_issue(1, owner_line="Owner team: alpha")]
    monkeypatch.setattr(hr, "load_settings", lambda: dict(approvals.HYGIENE_DEFAULTS))
    monkeypatch.setattr(hr, "fetch_snapshot", lambda: (issues, []))
    rc = hr.main(["--json", "--now", "2027-01-15T12:00:00Z", "--measurements", str(list_file)])
    assert rc == 0
    captured = capsys.readouterr()
    assert "JSON object" in captured.err
    assert json.loads(captured.out)["goal_governance"][0]["measurement_state"] == "unknown"


def test_policy_config_measurements_and_wake_gate_and_failure_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # F15, F16, and F21 survivors: config measurements_file, default file, config wake_command +
    # team_sessions only under --wake, failing wake_cmd -> restart, missing/failing restart -> exit 1
    mpath = tmp_path / "custom-m.json"
    mpath.write_text(
        json.dumps({"101": {"value": 100, "measured_at": FRESH_TS, "real": True}}),
        encoding="utf-8",
    )
    issues = [_promise_issue(101, owner_line="Owner team: alpha")]
    monkeypatch.setattr(hr, "fetch_snapshot", lambda: (issues, []))

    # Kills f2-config-file: reads cfg["measurements_file"] without --measurements
    cfg_m = {**approvals.HYGIENE_DEFAULTS, "measurements_file": str(mpath)}
    monkeypatch.setattr(hr, "load_settings", lambda: cfg_m)
    assert hr.main(["--json", "--now", "2027-01-15T12:00:00Z"]) == 0
    assert json.loads(capsys.readouterr().out)["goal_governance"][0]["measurement_state"] == "green"

    # Kills f2-default-file: reads .agents/hygiene-measurements.json from cwd
    default_dir = tmp_path / ".agents"
    default_dir.mkdir()
    (default_dir / "hygiene-measurements.json").write_text(
        json.dumps({"101": {"value": 100, "measured_at": FRESH_TS, "real": True}}),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(hr, "load_settings", lambda: dict(approvals.HYGIENE_DEFAULTS))
    assert hr.main(["--json", "--now", "2027-01-15T12:00:00Z"]) == 0
    assert json.loads(capsys.readouterr().out)["goal_governance"][0]["measurement_state"] == "green"

    # F15: wake_command in policy does NOT send on --json or --json --wake-plan without --wake
    wake_log = tmp_path / "wake.log"
    wake_script = tmp_path / "wake.py"
    wake_script.write_text(
        f"import json, sys\nopen({str(wake_log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n",
        encoding="utf-8",
    )
    sessions_file = tmp_path / "sessions.json"
    sessions_file.write_text(json.dumps({"beta": "sess-beta"}), encoding="utf-8")
    red_m = tmp_path / "red.json"
    red_m.write_text(
        json.dumps({"102": {"value": 250, "measured_at": FRESH_TS, "real": True}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        hr, "fetch_snapshot", lambda: ([_promise_issue(102, owner_line="Owner team: beta")], [])
    )
    cfg_wake = {
        **approvals.HYGIENE_DEFAULTS,
        "wake_command": f"{sys.executable} {wake_script}",
        "team_sessions": str(sessions_file),
    }
    monkeypatch.setattr(hr, "load_settings", lambda: cfg_wake)
    assert (
        hr.main(
            ["--json", "--wake-plan", "--now", "2027-01-15T12:00:00Z", "--measurements", str(red_m)]
        )
        == 0
    )
    capsys.readouterr()
    assert not wake_log.exists()

    # With --wake, uses policy wake_command and team_sessions (kills f1-config-wake-cmd & f1-config-sessions)
    assert (
        hr.main(["--json", "--wake", "--now", "2027-01-15T12:00:00Z", "--measurements", str(red_m)])
        == 0
    )
    out_wake = json.loads(capsys.readouterr().out)
    assert out_wake["wake_results"][0]["action"] == "messaged"
    assert len(wake_log.read_text(encoding="utf-8").splitlines()) == 1

    # Failing wake_cmd triggers restart_cmd (kills f1-wake-exit-code); missing restart_cmd fails loudly (F16)
    fail_wake = tmp_path / "fail_wake.py"
    fail_wake.write_text("import sys\nsys.exit(4)\n", encoding="utf-8")
    cfg_fail = {
        **approvals.HYGIENE_DEFAULTS,
        "wake_command": f"{sys.executable} {fail_wake}",
        "team_sessions": str(sessions_file),
    }
    monkeypatch.setattr(hr, "load_settings", lambda: cfg_fail)
    rc_no_restart = hr.main(
        ["--json", "--wake", "--now", "2027-01-15T12:00:00Z", "--measurements", str(red_m)]
    )
    assert rc_no_restart == 1
    out_fail = json.loads(capsys.readouterr().out)
    assert out_fail["wake_results"][0]["action"] == "restart_failed"
