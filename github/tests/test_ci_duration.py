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


def _make_range_api(jobs: list[dict[str, Any]]) -> Any:
    """Mock `gh api` honoring `created=START..END` filtering and newest-first ordering."""
    ordered = sorted(jobs, key=lambda j: j["created_at"], reverse=True)

    def api(endpoint: str) -> Any:
        if "/actions/runs?" in endpoint:
            q = endpoint.split("created=", 1)[1].split("&", 1)[0]
            start_s, end_s = q.split("..", 1)
            start_dt = cd.parse_iso_utc(start_s)
            end_dt = cd.parse_iso_utc(end_s)
            assert start_dt is not None and end_dt is not None
            matched = []
            for j in ordered:
                dt = cd.parse_iso_utc(j["created_at"])
                assert dt is not None
                if start_dt <= dt <= end_dt:
                    matched.append(_make_raw_run(run_id=j["run_id"], name="CI", created_at=dt))
            return [{"total_count": len(matched), "workflow_runs": matched}]
        rid = int(endpoint.split("/runs/", 1)[1].split("/", 1)[0])
        return [{"jobs": [j for j in jobs if j["run_id"] == rid]}]

    return api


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


def test_queue_wait_vs_exec_split_clock_skew_and_missing_timestamps() -> None:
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

    # Incomplete jobs or missing started_at/completed_at are skipped (kills m11)
    assert (
        cd.build_job_record(
            "example/app", "CI", _make_raw_job(created_at=created, status="in_progress")
        )
        is None
    )
    no_start = {**_make_raw_job(created_at=created), "started_at": None}
    assert cd.build_job_record("example/app", "CI", no_start) is None
    no_end = {**_make_raw_job(created_at=created), "completed_at": None}
    assert cd.build_job_record("example/app", "CI", no_end) is None


def test_percentile_interpolation() -> None:
    assert cd.percentile([], 50) == 0.0
    assert cd.percentile([42.0], 95) == 42.0
    values = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert cd.percentile(values, 50) == pytest.approx(30.0)
    assert cd.percentile(values, 95) == pytest.approx(48.0)


def test_load_config_valid_and_strict_validation(tmp_path: Path) -> None:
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

    # Invalid: unknown top-level key typo (F4)
    typo_top = tmp_path / "typo_top.yml"
    typo_top.write_text(
        "repos: [example/app]\nbudget:\n  - max_exec_seconds: 1\n", encoding="utf-8"
    )
    with pytest.raises(cd.MonitorError, match="unknown config key"):
        cd.load_config(typo_top)

    # Invalid: unknown rule key typo (F4)
    typo_rule = tmp_path / "typo_rule.yml"
    typo_rule.write_text("budgets:\n  - jobs: lint\n    max_exec_seconds: 1\n", encoding="utf-8")
    with pytest.raises(cd.MonitorError, match="unknown key"):
        cd.load_config(typo_rule)

    # Invalid: non-finite floats (.inf, .nan) rejected (F3/F4)
    inf_cfg = tmp_path / "inf.yml"
    inf_cfg.write_text("baseline_window_hours: .inf\n", encoding="utf-8")
    with pytest.raises(cd.MonitorError, match="finite"):
        cd.load_config(inf_cfg)

    nan_cfg = tmp_path / "nan.yml"
    nan_cfg.write_text("regression_min_duration_s: .nan\n", encoding="utf-8")
    with pytest.raises(cd.MonitorError, match="finite"):
        cd.load_config(nan_cfg)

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


def test_budget_breaches_exec_queue_wall_and_per_dimension_precedence() -> None:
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
                exec_s=75.0,  # exceeds 45s exec budget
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
        cd.build_job_record(
            "example/app",
            "PR Checks",
            _make_raw_job(
                job_id=3,
                run_id=11,
                name="queue-slow",
                created_at=created,
                queue_s=31.0,  # exceeds 30s queue budget (kills m07)
                exec_s=10.0,
                labels=["ubuntu-latest"],
            ),
        ),
        cd.build_job_record(
            "example/app",
            "PR Checks",
            _make_raw_job(
                job_id=4,
                run_id=12,
                name="wall-slow",
                created_at=created,
                queue_s=20.0,
                exec_s=35.0,  # wall=55s > 50s wall budget (kills m08)
                labels=["ubuntu-latest"],
            ),
        ),
    ]
    clean_jobs = [j for j in jobs if j is not None]
    cfg = cd.MonitorConfig(
        window_hours=24.0,
        baseline_window_hours=168.0,
        top_steps=2,
        budgets=(
            # Wildcard queue rule listed FIRST must NOT shadow specific exec/wall rules (F5)
            cd.BudgetRule(repo="*", workflow="*", job="*", max_queue_seconds=30.0),
            cd.BudgetRule(repo="*", workflow="*", job="*metadata*", max_exec_seconds=45.0),
            cd.BudgetRule(
                repo="example/app", workflow="PR Checks", job="fast-*", max_exec_seconds=60.0
            ),
            cd.BudgetRule(repo="*", workflow="*", job="wall-slow", max_wall_seconds=50.0),
        ),
    )

    report = cd.analyze_jobs(clean_jobs, cfg, NOW, ["example/app"])
    assert report["summary"]["total_jobs"] == 4
    assert report["summary"]["budget_breaches"] == 3
    assert report["summary"]["regressions"] == 0
    assert report["summary"]["github_hosted_minutes"] == pytest.approx(
        (75 + 10 + 35) / 60.0, abs=0.01
    )
    assert report["summary"]["self_hosted_minutes"] == pytest.approx(1.0)

    by_name = {a["job"]: a for a in report["alerts"]}
    assert set(by_name) == {"pr-metadata", "queue-slow", "wall-slow"}
    assert [s["name"] for s in by_name["pr-metadata"]["slowest_steps"]] == [
        "Upload huge cache",
        "Check labels",
    ]
    assert "queue 31.0s > budget 30.0s" in by_name["queue-slow"]["message"]
    assert "wall 55.0s > budget 50.0s" in by_name["wall-slow"]["message"]


def test_regression_detection_boundaries_min_samples_and_baseline_lower_bound() -> None:
    base_t1 = NOW - timedelta(days=3)
    base_t2 = NOW - timedelta(days=2)
    too_old = NOW - timedelta(days=12)  # outside 24h + 7d baseline (kills m09)
    cur_t = NOW - timedelta(hours=3)

    all_jobs = [
        # Regressed job: baseline p50 = 30s (2 samples), current p50 = 75s (2.5x > 2.0x) -> ALERT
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
        # Boundary job: baseline p50 = 30s, current p50 = 60s (exact 2.0x) -> NO ALERT (kills m02)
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
            "example/app", "CI", _make_raw_job(job_id=6, name="test", created_at=cur_t, exec_s=60.0)
        ),
        # Tiny jitter job: baseline p50 = 2s, current p50 = 6s (< 10s min_duration) -> NO ALERT (kills m04)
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
            "example/app", "CI", _make_raw_job(job_id=9, name="tiny", created_at=cur_t, exec_s=6.0)
        ),
        # Single baseline sample (< min_samples=2) -> NO ALERT (kills m03)
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(job_id=10, name="one-base", created_at=base_t1, exec_s=20.0),
        ),
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(job_id=11, name="one-base", created_at=cur_t, exec_s=80.0),
        ),
        # Stale baseline older than baseline_start -> ignored, NO ALERT (kills m09)
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(job_id=12, name="stale-base", created_at=too_old, exec_s=20.0),
        ),
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(
                job_id=13, name="stale-base", created_at=too_old + timedelta(minutes=5), exec_s=20.0
            ),
        ),
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(job_id=14, name="stale-base", created_at=cur_t, exec_s=90.0),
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


def test_f2_skipped_and_cancelled_jobs_excluded_from_duration_stats_not_minutes() -> None:
    base = [
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(
                job_id=i, name="build", created_at=NOW - timedelta(days=3, minutes=i), exec_s=100.0
            ),
        )
        for i in (1, 2, 3)
    ]
    real = [
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(
                job_id=10, name="build", created_at=NOW - timedelta(hours=1), exec_s=500.0
            ),
        )
    ]
    skipped = [
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(
                job_id=20 + i,
                name="build",
                created_at=NOW - timedelta(hours=2, minutes=i),
                exec_s=0.0,
                conclusion="skipped",
            ),
        )
        for i in range(3)
    ]
    cancelled = [
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(
                job_id=30 + i,
                name="build",
                created_at=NOW - timedelta(hours=2, minutes=i),
                exec_s=20.0,
                conclusion="cancelled",
            ),
        )
        for i in range(3)
    ]
    cfg = cd.MonitorConfig(window_hours=24.0, baseline_window_hours=168.0)

    # Skipped + cancelled jobs do not dilute p50 (stays 500.0s -> regression fires!),
    # while cancelled execution time (3 * 20s = 60s = 1.0m) is still counted in runner minutes.
    jobs = [j for j in (base + real + skipped + cancelled) if j is not None]
    report = cd.analyze_jobs(jobs, cfg, NOW, ["example/app"])
    assert report["summary"]["total_jobs"] == 1
    assert report["summary"]["excluded_jobs"] == 6
    assert report["summary"]["regressions"] == 1
    assert report["by_job"][0]["exec_p50_s"] == 500.0
    assert report["summary"]["github_hosted_minutes"] == pytest.approx(
        (500.0 + 60.0) / 60.0, abs=0.01
    )

    # Skipped-only baseline yields baseline_p50_s=None (not 0.0)
    skip_base = [
        cd.build_job_record(
            "example/app",
            "CI",
            _make_raw_job(
                job_id=i,
                name="build",
                created_at=NOW - timedelta(days=3, minutes=i),
                exec_s=0.0,
                conclusion="skipped",
            ),
        )
        for i in (1, 2, 3)
    ]
    report_sb = cd.analyze_jobs(
        [j for j in (skip_base + real) if j is not None], cfg, NOW, ["example/app"]
    )
    assert report_sb["summary"]["baseline_jobs"] == 0
    assert report_sb["by_job"][0]["baseline_p50_s"] is None


def test_f1_separate_baseline_fetch_truncation_warning_and_range_split(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # 200 current runs at 500s + 3 baseline runs at 100s -> baseline is NEVER starved!
    base = [
        _make_raw_job(
            job_id=i,
            run_id=i,
            name="build",
            created_at=NOW - timedelta(days=3, minutes=i),
            exec_s=100.0,
        )
        for i in (1, 2, 3)
    ]
    current_200 = [
        _make_raw_job(
            job_id=100 + i,
            run_id=100 + i,
            name="build",
            created_at=NOW - timedelta(minutes=i + 1),
            exec_s=500.0,
        )
        for i in range(200)
    ]
    api = _make_range_api(base + current_200)
    rc = cd.main(["--repo", "example/app", "--format", "json"], api_runner=api, now=NOW)
    out = capsys.readouterr()
    data = json.loads(out.out)
    assert rc == 1
    assert data["summary"]["total_jobs"] == 200
    assert data["summary"]["baseline_jobs"] == 3
    assert data["summary"]["regressions"] == 1
    assert data["summary"]["truncated"] is False

    # Truncation when runs exceed --max-runs-per-repo (kills m06): warns on stderr & exits 2
    small_cur = [
        _make_raw_job(
            job_id=10 + i,
            run_id=10 + i,
            name="ok",
            created_at=NOW - timedelta(minutes=i + 1),
            exec_s=20.0,
        )
        for i in range(5)
    ]
    rc_trunc = cd.main(
        [
            "--repo",
            "example/app",
            "--format",
            "json",
            "--baseline-window",
            "0",
            "--max-runs-per-repo",
            "2",
        ],
        api_runner=_make_range_api(small_cur),
        now=NOW,
    )
    out_trunc = capsys.readouterr()
    data_trunc = json.loads(out_trunc.out)
    assert rc_trunc == 2
    assert data_trunc["summary"]["total_jobs"] == 2
    assert data_trunc["summary"]["truncated"] is True
    assert "truncated to 2 of 5" in out_trunc.err

    # Range bisection when total_count > len(runs) and len(runs) >= cap
    monkeypatch.setattr(cd, "GITHUB_RUNS_SEARCH_CAP", 2)
    r1 = _make_raw_run(run_id=1, created_at=NOW - timedelta(hours=20))
    r2 = _make_raw_run(run_id=2, created_at=NOW - timedelta(hours=18))
    r3 = _make_raw_run(run_id=3, created_at=NOW - timedelta(hours=2))
    calls: list[str] = []

    def capped_api(endpoint: str) -> Any:
        calls.append(endpoint)
        if "/actions/runs?" in endpoint:
            q = endpoint.split("created=", 1)[1].split("&", 1)[0]
            s_dt, e_dt = cd.parse_iso_utc(q.split("..")[0]), cd.parse_iso_utc(q.split("..")[1])
            assert s_dt and e_dt
            in_range = [
                r for r in (r3, r2, r1) if s_dt <= cd.parse_iso_utc(r["created_at"]) <= e_dt
            ]
            return [{"total_count": len(in_range), "workflow_runs": in_range[:2]}]
        rid = int(endpoint.split("/runs/", 1)[1].split("/", 1)[0])
        return [
            {
                "jobs": [
                    _make_raw_job(
                        job_id=rid, run_id=rid, created_at=NOW - timedelta(hours=1), exec_s=15.0
                    )
                ]
            }
        ]

    recs, trunc, warns = cd.fetch_repo_jobs(
        "example/app", NOW - timedelta(hours=24), NOW, api_runner=capped_api, max_runs=0
    )
    assert trunc is False
    assert warns == []
    assert sorted(r.run_id for r in recs) == [1, 2, 3]
    assert sum(1 for c in calls if "/actions/runs?" in c) == 3  # root + left + right


def test_multipage_slurp_and_default_gh_api_flags_and_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Multi-page slurped response reads page 2 as well as page 1 (kills m10)
    t1 = NOW - timedelta(hours=2)
    t2 = NOW - timedelta(hours=1)

    def paged_api(endpoint: str) -> Any:
        if "/actions/runs?" in endpoint:
            return [
                {"total_count": 2, "workflow_runs": [_make_raw_run(run_id=1, created_at=t1)]},
                {"total_count": 2, "workflow_runs": [_make_raw_run(run_id=2, created_at=t2)]},
            ]
        rid = int(endpoint.split("/runs/", 1)[1].split("/", 1)[0])
        return [
            {
                "jobs": [
                    _make_raw_job(
                        job_id=rid * 10, run_id=rid, name="p1", created_at=t1, exec_s=10.0
                    )
                ]
            },
            {
                "jobs": [
                    _make_raw_job(
                        job_id=rid * 10 + 1, run_id=rid, name="p2", created_at=t1, exec_s=12.0
                    )
                ]
            },
        ]

    recs, trunc, _ = cd.fetch_repo_jobs(
        "example/app", NOW - timedelta(hours=24), NOW, api_runner=paged_api
    )
    assert trunc is False
    assert len(recs) == 4

    # default_gh_api passes --paginate --slurp (kills m05) and raises MonitorError on failure (kills m12)
    seen_cmd: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen_cmd.append(cmd)
        if "fail" in cmd[-1]:
            return subprocess.CompletedProcess(cmd, 1, "", "HTTP 500")
        return subprocess.CompletedProcess(cmd, 0, '[{"ok": true}]', "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert cd.default_gh_api("repos/example/app/actions/runs") == [{"ok": True}]
    assert seen_cmd[0] == ["gh", "api", "--paginate", "--slurp", "repos/example/app/actions/runs"]

    with pytest.raises(cd.MonitorError, match="HTTP 500"):
        cd.default_gh_api("repos/example/app/fail")

    # Missing gh binary raises MonitorError (F3 -> exit 2, never 1)
    def missing_gh(*_args: Any, **_kwargs: Any) -> Any:
        raise FileNotFoundError(2, "No such file or directory", "gh")

    monkeypatch.setattr(subprocess, "run", missing_gh)
    with pytest.raises(cd.MonitorError, match="failed to invoke gh"):
        cd.default_gh_api("repos/example/app/actions/runs")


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
        [
            "--config",
            str(cfg_path),
            "--window",
            "24h",
            "--baseline-window",
            "0",
            "--format",
            "markdown",
        ],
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
        [
            "--config",
            str(cfg_path),
            "--baseline-window",
            "0",
            "--format",
            "json",
            "--no-fail-on-alert",
        ],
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
        [
            "--config",
            str(cfg_path),
            "--baseline-window",
            "0",
            "--format",
            "prom",
            "--output",
            str(prom_file),
        ],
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

    # Error exits are ALWAYS 2, never 1 (F3)
    assert cd.main([], api_runner=fake_api, now=NOW) == 2
    assert "no repositories specified" in capsys.readouterr().err

    assert (
        cd.main(["--repo", "example/app", "--window", "100000000d"], api_runner=fake_api, now=NOW)
        == 2
    )
    assert "out of range" in capsys.readouterr().err

    assert (
        cd.main(
            ["--repo", "example/app", "--baseline-window", "0", "--output", str(tmp_path)],
            api_runner=fake_api,
            now=NOW,
        )
        == 2
    )
    assert "error:" in capsys.readouterr().err


@pytest.mark.slow  # spawns child Python and fake gh processes to test CLI entrypoint end-to-end
def test_subprocess_with_fake_gh_on_path(tmp_path: Path) -> None:
    cur_t = NOW - timedelta(hours=1)
    runs_json = json.dumps(
        [
            {
                "total_count": 1,
                "workflow_runs": [_make_raw_run(run_id=77, name="CI", created_at=cur_t)],
            }
        ]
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
            "--baseline-window",
            "0",
            "--now",
            _iso(NOW),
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
