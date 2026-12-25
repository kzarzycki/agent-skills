"""Unit tests for gh-quota's CI job duration monitor and slow-job alerting script (#5354)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "gh-quota" / "scripts" / "ci_duration.py"
spec = importlib.util.spec_from_file_location("ci_duration", SCRIPT)
assert spec and spec.loader
cd = importlib.util.module_from_spec(spec)
sys.modules["ci_duration"] = cd
spec.loader.exec_module(cd)

NOW = datetime(2026, 6, 15, 12, 0, 0, tzinfo=UTC)


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _make_raw_job(
    *,
    job_id: int = 101,
    run_id: int = 1001,
    name: str = "unit-tests",
    created_at: datetime,
    queue_s: float = 10.0,
    exec_s: float = 40.0,
    labels: list[str] | None = None,
    steps: list[tuple[str, float]] | None = None,
    status: str = "completed",
    conclusion: str = "success",
    html_url: str = "https://github.com/example/app/actions/runs/1001/job/101",
) -> dict[str, Any]:
    started = created_at + timedelta(seconds=queue_s)
    completed = started + timedelta(seconds=exec_s)
    raw_steps: list[dict[str, Any]] = []
    cursor = started
    for idx, (step_name, dur) in enumerate(steps or [], start=1):
        step_end = cursor + timedelta(seconds=dur)
        raw_steps.append(
            {
                "name": step_name,
                "number": idx,
                "status": "completed",
                "conclusion": "success",
                "started_at": _iso(cursor),
                "completed_at": _iso(step_end),
            }
        )
        cursor = step_end
    return {
        "id": job_id,
        "run_id": run_id,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "created_at": _iso(created_at),
        "started_at": _iso(started),
        "completed_at": _iso(completed),
        "labels": labels if labels is not None else ["ubuntu-latest"],
        "html_url": html_url,
        "steps": raw_steps,
    }


def _make_raw_run(
    *,
    run_id: int,
    name: str = "CI",
    created_at: datetime,
    status: str = "completed",
    conclusion: str = "success",
) -> dict[str, Any]:
    return {
        "id": run_id,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "created_at": _iso(created_at),
    }


def test_parse_window_hours_supports_units_and_rejects_invalid() -> None:
    assert cd.parse_window_hours("24") == pytest.approx(24.0)
    assert cd.parse_window_hours("24h") == pytest.approx(24.0)
    assert cd.parse_window_hours("7d") == pytest.approx(168.0)
    assert cd.parse_window_hours("90m") == pytest.approx(1.5)
    assert cd.parse_window_hours("3600s") == pytest.approx(1.0)
    assert cd.parse_window_hours(12) == pytest.approx(12.0)
    assert cd.parse_window_hours(0) == pytest.approx(0.0)
    with pytest.raises(ValueError):
        cd.parse_window_hours("-5h")
    with pytest.raises(ValueError):
        cd.parse_window_hours("abc")
    with pytest.raises(ValueError):
        cd.parse_window_hours(True)


def test_parse_iso_utc_and_classify_runner() -> None:
    dt = cd.parse_iso_utc("2026-06-15T10:30:00Z")
    assert dt == datetime(2026, 6, 15, 10, 30, 0, tzinfo=UTC)
    dt_offset = cd.parse_iso_utc("2026-06-15T12:30:00+02:00")
    assert dt_offset == dt
    assert cd.parse_iso_utc(None) is None
    assert cd.parse_iso_utc("not-a-date") is None

    assert cd.classify_runner(["ubuntu-latest"]) == "github_hosted"
    assert cd.classify_runner([]) == "github_hosted"
    assert cd.classify_runner(["self-hosted", "linux", "x64"]) == "self_hosted"
    assert cd.classify_runner(["Self-Hosted"]) == "self_hosted"
    assert cd.classify_runner(["self-hosted-arm64"]) == "self_hosted"


def test_queue_wait_vs_exec_split_and_clock_skew() -> None:
    created = NOW - timedelta(hours=1)
    raw = _make_raw_job(
        created_at=created,
        queue_s=25.0,
        exec_s=95.0,
        labels=["self-hosted", "linux"],
        steps=[("Checkout", 5.0), ("Upload cache", 65.0), ("Tests", 25.0)],
    )
    rec = cd.build_job_record("example/app", "CI", raw)
    assert rec is not None
    assert rec.queue_wait_s == pytest.approx(25.0)
    assert rec.exec_s == pytest.approx(95.0)
    assert rec.wall_s == pytest.approx(120.0)
    assert rec.runner_type == "self_hosted"
    assert [s["name"] for s in cd.top_slowest_steps(rec, limit=2)] == ["Upload cache", "Tests"]

    # Clock skew: started_at 2s before created_at clamps queue wait to 0.0
    skewed = _make_raw_job(created_at=created, queue_s=-2.0, exec_s=30.0)
    rec_skew = cd.build_job_record("example/app", "CI", skewed)
    assert rec_skew is not None
    assert rec_skew.queue_wait_s == 0.0
    assert rec_skew.exec_s == pytest.approx(30.0)

    # Incomplete jobs are skipped
    in_progress = _make_raw_job(created_at=created, status="in_progress")
    assert cd.build_job_record("example/app", "CI", in_progress) is None


def test_percentile_interpolation() -> None:
    assert cd.percentile([], 50) == 0.0
    assert cd.percentile([42.0], 95) == 42.0
    values = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert cd.percentile(values, 50) == pytest.approx(30.0)
    assert cd.percentile(values, 95) == pytest.approx(48.0)


def test_load_config_valid_and_invalid(tmp_path: Path) -> None:
    cfg_file = tmp_path / "budgets.yml"
    cfg_file.write_text(
        """repos:
  - example/app
  - example/lib
window_hours: 12
baseline_window_hours: 72
regression_factor: 2.5
regression_min_samples: 3
regression_min_duration_s: 15
top_steps: 3
budgets:
  - repo: '*'
    job: '*metadata*'
    max_seconds: 45
  - repo: 'example/app'
    workflow: 'CI'
    job: 'lint*'
    max_exec_seconds: 60
    max_queue_seconds: 20
""",
        encoding="utf-8",
    )
    cfg = cd.load_config(cfg_file)
    assert cfg.repos == ("example/app", "example/lib")
    assert cfg.window_hours == 12.0
    assert cfg.baseline_window_hours == 72.0
    assert cfg.regression_factor == 2.5
    assert cfg.regression_min_samples == 3
    assert cfg.regression_min_duration_s == 15.0
    assert cfg.top_steps == 3
    assert len(cfg.budgets) == 2
    assert cfg.budgets[0].max_exec_seconds == 45.0
    assert cfg.budgets[1].max_queue_seconds == 20.0

    # Invalid: rule missing all thresholds
    bad_rule = tmp_path / "bad_rule.yml"
    bad_rule.write_text("budgets:\n  - repo: '*'\n    job: 'test'\n", encoding="utf-8")
    with pytest.raises(cd.MonitorError, match="at least one"):
        cd.load_config(bad_rule)

    # Invalid: non-mapping root
    bad_root = tmp_path / "bad_root.yml"
    bad_root.write_text("- not-a-mapping\n", encoding="utf-8")
    with pytest.raises(cd.MonitorError, match="YAML mapping"):
        cd.load_config(bad_root)

    # Invalid: missing file
    with pytest.raises(cd.MonitorError, match="cannot read"):
        cd.load_config(tmp_path / "does-not-exist.yml")


def test_budget_breach_slowest_steps_and_runner_minutes() -> None:
    created = NOW - timedelta(hours=2)
    jobs = [
        cd.build_job_record(
            "example/app",
            "PR Checks",
            _make_raw_job(
                job_id=1,
                run_id=10,
                name="pr-metadata",
                created_at=created,
                queue_s=5.0,
                exec_s=75.0,  # exceeds 45s budget
                labels=["ubuntu-latest"],
                steps=[
                    ("Checkout", 3.0),
                    ("Upload huge cache", 52.0),
                    ("Check labels", 12.0),
                    ("Post summary", 8.0),
                ],
            ),
        ),
        cd.build_job_record(
            "example/app",
            "PR Checks",
            _make_raw_job(
                job_id=2,
                run_id=10,
                name="fast-lint",
                created_at=created,
                queue_s=15.0,
                exec_s=60.0,  # exact boundary == 60s -> no breach
                labels=["self-hosted", "linux"],
                steps=[("Run ruff", 60.0)],
            ),
        ),
    ]
    clean_jobs = [j for j in jobs if j is not None]
    cfg = cd.MonitorConfig(
        window_hours=24.0,
        baseline_window_hours=168.0,
        top_steps=2,
        budgets=(
            cd.BudgetRule(repo="*", workflow="*", job="*metadata*", max_exec_seconds=45.0),
            cd.BudgetRule(
                repo="example/app", workflow="PR Checks", job="fast-*", max_exec_seconds=60.0
            ),
        ),
    )

    report = cd.analyze_jobs(clean_jobs, cfg, NOW, ["example/app"])
    assert report["summary"]["total_jobs"] == 2
    assert report["summary"]["budget_breaches"] == 1
    assert report["summary"]["regressions"] == 0
    assert report["summary"]["github_hosted_minutes"] == pytest.approx(1.25)  # 75s
    assert report["summary"]["self_hosted_minutes"] == pytest.approx(1.0)  # 60s
    assert report["summary"]["total_runner_minutes"] == pytest.approx(2.25)

    [alert] = report["alerts"]
    assert alert["kind"] == "budget_breach"
    assert alert["job"] == "pr-metadata"
    assert alert["details"]["queue_wait_s"] == 5.0
    assert alert["details"]["exec_s"] == 75.0
    assert [s["name"] for s in alert["slowest_steps"]] == ["Upload huge cache", "Check labels"]


def test_regression_detection_strictly_over_2x_vs_baseline() -> None:
    # Baseline jobs (3 days ago): exec = 30s, 30s -> baseline p50 = 30s
    base_t1 = NOW - timedelta(days=3)
    base_t2 = NOW - timedelta(days=2)
    cur_t = NOW - timedelta(hours=3)

    all_jobs = [
        # Regressed job: baseline p50 = 30s, current p50 = 75s (2.5x > 2.0x) -> ALERT
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(job_id=1, name="build", created_at=base_t1, exec_s=30.0),
        ),
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(job_id=2, name="build", created_at=base_t2, exec_s=30.0),
        ),
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(
                job_id=3,
                name="build",
                created_at=cur_t,
                exec_s=75.0,
                steps=[("Compile", 65.0), ("Checkout", 10.0)],
            ),
        ),
        # Boundary job: baseline p50 = 30s, current p50 = 60s (exact 2.0x) -> NO ALERT
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(job_id=4, name="test", created_at=base_t1, exec_s=30.0),
        ),
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(job_id=5, name="test", created_at=base_t2, exec_s=30.0),
        ),
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(job_id=6, name="test", created_at=cur_t, exec_s=60.0),
        ),
        # Tiny jitter job: baseline p50 = 2s, current p50 = 6s (3x, but < 10s min_duration) -> NO ALERT
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(job_id=7, name="tiny", created_at=base_t1, exec_s=2.0),
        ),
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(job_id=8, name="tiny", created_at=base_t2, exec_s=2.0),
        ),
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(job_id=9, name="tiny", created_at=cur_t, exec_s=6.0),
        ),
    ]
    clean_jobs = [j for j in all_jobs if j is not None]
    cfg = cd.MonitorConfig(
        window_hours=24.0,
        baseline_window_hours=168.0,
        regression_factor=2.0,
        regression_min_samples=2,
        regression_min_duration_s=10.0,
    )
    report = cd.analyze_jobs(clean_jobs, cfg, NOW, ["example/app"])
    assert report["summary"]["regressions"] == 1
    assert report["summary"]["budget_breaches"] == 0
    [alert] = report["alerts"]
    assert alert["kind"] == "regression"
    assert alert["job"] == "build"
    assert alert["details"]["ratio"] == 2.5
    assert alert["slowest_steps"][0]["name"] == "Compile"


def test_formats_markdown_json_prom_and_cli_exit_codes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cur_t = NOW - timedelta(hours=1)
    runs_resp = [{"workflow_runs": [_make_raw_run(run_id=501, name='CI "Main"', created_at=cur_t)]}]
    jobs_resp = [
        {
            "jobs": [
                _make_raw_job(
                    job_id=901,
                    run_id=501,
                    name="lint",
                    created_at=cur_t,
                    queue_s=12.0,
                    exec_s=90.0,
                    labels=["ubuntu-latest"],
                    steps=[("Run linter", 80.0), ("Checkout", 10.0)],
                )
            ]
        }
    ]

    def fake_api(endpoint: str) -> Any:
        if "/actions/runs?" in endpoint:
            return runs_resp
        if "/actions/runs/501/jobs" in endpoint:
            return jobs_resp
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    cfg_path = tmp_path / "cfg.yml"
    cfg_path.write_text(
        "repos:\n  - example/app\nbudgets:\n  - job: 'lint'\n    max_exec_seconds: 60\n",
        encoding="utf-8",
    )

    # Markdown + alert -> exit 1
    rc_md = cd.main(
        ["--config", str(cfg_path), "--window", "24h", "--format", "markdown"],
        api_runner=fake_api,
        now=NOW,
    )
    out_md = capsys.readouterr().out
    assert rc_md == 1
    assert "BUDGET BREACH" in out_md
    assert "Run linter" in out_md
    assert "queue `12.0s` + exec `90.0s`" in out_md

    # JSON + --no-fail-on-alert -> exit 0
    rc_json = cd.main(
        ["--config", str(cfg_path), "--format", "json", "--no-fail-on-alert"],
        api_runner=fake_api,
        now=NOW,
    )
    payload = json.loads(capsys.readouterr().out)
    assert rc_json == 0
    assert payload["summary"]["budget_breaches"] == 1
    assert payload["alerts"][0]["slowest_steps"][0]["name"] == "Run linter"

    # Prometheus format with escaped quotes in workflow name + --output file
    prom_file = tmp_path / "ci.prom"
    rc_prom = cd.main(
        ["--config", str(cfg_path), "--format", "prom", "--output", str(prom_file)],
        api_runner=fake_api,
        now=NOW,
    )
    assert rc_prom == 1
    prom_text = prom_file.read_text(encoding="utf-8")
    assert "# TYPE ci_job_exec_duration_seconds gauge" in prom_text
    assert 'workflow="CI \\"Main\\""' in prom_text
    assert (
        'ci_job_alert_active{repo="example/app",workflow="CI \\"Main\\"",job="lint",kind="budget_breach"} 1'
        in prom_text
    )

    # Missing repo -> exit 2
    rc_err = cd.main([], api_runner=fake_api, now=NOW)
    assert rc_err == 2
    assert "no repositories specified" in capsys.readouterr().err


def test_subprocess_with_fake_gh_on_path(tmp_path: Path) -> None:
    cur_t = datetime.now(UTC) - timedelta(hours=1)
    runs_json = json.dumps(
        [{"workflow_runs": [_make_raw_run(run_id=77, name="CI", created_at=cur_t)]}]
    )
    jobs_json = json.dumps(
        [
            {
                "jobs": [
                    _make_raw_job(
                        job_id=88,
                        run_id=77,
                        name="unit",
                        created_at=cur_t,
                        queue_s=4.0,
                        exec_s=20.0,
                        labels=["ubuntu-latest"],
                    )
                ]
            }
        ]
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_gh = fake_bin / "gh"
    fake_gh.write_text(
        f"""#!/usr/bin/env python3
import sys
endpoint = sys.argv[-1]
if "/actions/runs?" in endpoint:
    print({runs_json!r})
elif "/actions/runs/77/jobs" in endpoint:
    print({jobs_json!r})
else:
    sys.stderr.write("unexpected: " + endpoint)
    sys.exit(1)
""",
        encoding="utf-8",
    )
    fake_gh.chmod(0o755)

    env = {**os.environ, "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"}
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--repo",
            "example/app",
            "--window",
            "24h",
            "--format",
            "json",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["summary"]["total_jobs"] == 1
    assert data["by_job"][0]["exec_p50_s"] == 20.0
    assert data["by_job"][0]["queue_p50_s"] == 4.0
