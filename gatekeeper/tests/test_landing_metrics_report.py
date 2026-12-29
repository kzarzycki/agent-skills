"""#5659's report side: the phases `loop_metrics.py` prints from a PR's timing entry add up, and a PR without one
is `unknown`."""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[2] / "loop/skills/engineering-loop/scripts/loop_metrics.py"
)
spec = importlib.util.spec_from_file_location("loop_metrics_under_gatekeeper", SCRIPT)
assert spec and spec.loader
metrics = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = metrics
spec.loader.exec_module(metrics)

READY = dt.datetime(2026, 11, 18, 10, tzinfo=dt.UTC)
MERGED = READY + dt.timedelta(hours=2)


def row(found: dict) -> dict:
    return {"phases": found, "seconds": 7200, "entry": None}


def test_landing_metrics_report_phases_add_up_with_an_explicit_unknown() -> None:
    entry = {
        "verdicts": [{"at": "2026-11-18T11:00:00Z", "satisfied": True}],
        "commits": [],
        "runs": [
            {
                "step": "test",
                "at": "2026-11-18T10:30:00Z",
                "seconds": 600,
                "slot_wait": None,
                "result": "passed",
            }
        ],
        "proof": "2026-11-18T11:00:00Z",
    }
    found = metrics.phases(entry, READY, MERGED)
    assert found["checks"] is None and found["waiting for a machine"] is None
    assert found["unknown"] == 600
    assert sum(value for value in found.values() if value is not None) == 7200


def test_landing_metrics_one_unknown_wait_moves_the_known_runs_time_into_unknown() -> None:
    def run(end: str, wait: int | None) -> dict:
        at = f"2026-11-18T{end}:00Z"
        return {"step": "test", "at": at, "seconds": 600, "slot_wait": wait, "result": "passed"}

    entry = {"verdicts": [], "runs": [run("10:30", None), run("11:30", 0)]}
    found = metrics.phases(entry, READY, MERGED)
    assert found["checks"] is None and found["unknown"] == 7200


def test_landing_metrics_a_pr_landed_before_prints_unknown() -> None:
    text = metrics.phase_text([row(metrics.phases(None, READY, MERGED))])
    for phase in ("review", "fixing", "checks", "waiting for a machine", "waiting to land"):
        assert f"{phase} unknown" in text
    assert "unknown 2h00m" in text


def stamp(clock: str) -> str:
    return f"2026-11-18T{clock}:00Z"


def red_entry(**over) -> dict:
    run = {"step": "test", "head": "a", "seconds": 60, "slot_wait": 0, "result": "failed"}
    fixed = {"step": "test", "head": "b", "seconds": 60, "slot_wait": 0, "result": "passed"}
    return {
        "verdicts": [],
        "commits": [stamp("11:30")],
        "runs": [run | {"at": stamp("10:10")}, fixed | {"at": stamp("10:31")}],
    } | over


def test_landing_metrics_fixing_ends_at_the_first_run_on_a_new_head_after_a_rebase() -> None:
    assert metrics.phases(red_entry(), READY, MERGED)["fixing"] == 20 * 60


def test_landing_metrics_fixing_is_unknown_without_commits_runs_or_verdicts() -> None:
    for over in ({"commits": None}, {"commits": []}, {"runs": []}, {"verdicts": None}):
        assert metrics.phases(red_entry(**over), READY, MERGED)["fixing"] is None, over


def timed(head: str, end: str, result: str, **over) -> dict:
    run = {"step": "test", "head": head, "seconds": 60, "slot_wait": 0, "result": result}
    return run | {"at": stamp(end)} | over


def fixing(runs: list[dict], verdicts: list[dict] | None = None) -> float | None:
    entry = {"verdicts": verdicts or [], "commits": [stamp("09:00")], "runs": runs}
    return metrics.phases(entry, READY, MERGED)["fixing"]


def test_landing_metrics_a_combined_run_after_a_flaky_red_is_no_fix() -> None:
    runs = [timed("a", "10:10", "failed"), timed("a", "10:20", "passed")]
    assert fixing([*runs, timed("z", "11:50", "passed", combined=True)]) == 0


def test_landing_metrics_a_rerun_on_the_same_head_is_no_fix() -> None:
    assert fixing([timed("a", "10:10", "failed"), timed("a", "10:31", "passed")]) == 0


def test_landing_metrics_a_red_verdicts_fix_ends_at_the_first_run_on_a_new_head() -> None:
    red = {"head": "a", "at": stamp("10:10"), "satisfied": False}
    assert fixing([timed("b", "10:31", "passed")], [red]) == 20 * 60
    assert fixing([timed("a", "10:31", "passed")], [red]) == 0
