"""approvals.py: `check merge` and `land` name the base's failed push run as advice (including when its jobs show the
pipeline down, #4092) and say nothing of a green one (#2565)."""

from __future__ import annotations

import subprocess

import pytest
from approvals_harness import LOOP, TRACKER, VERDICT, approvals, approved, pull
from test_approvals import in_project

REAL = approvals.red_base
URL = "https://github.com/o/r/actions/runs/9/job/1"


def check(conclusion: str, url: str = URL) -> dict[str, str]:
    return {"conclusion": conclusion, "url": url, "head_sha": "a" * 40}


def checks(conclusion: str) -> dict[str, dict[str, str]]:
    return {"test": check(conclusion), "loop:approvals": check("FAILURE", "x")}


def flow(
    run: int = 9,
    event: str = "push",
    workflow: int = 1,
    status: str = "completed",
    conclusion: str | None = "failure",
) -> dict[str, object]:
    """An Actions run as the listing gives it; a higher `run` is a newer one."""
    return {
        "id": run,
        "run_number": run,
        "event": event,
        "workflow_id": workflow,
        "status": status,
        "conclusion": conclusion,
    }


def listing(monkeypatch: pytest.MonkeyPatch, *flows: dict[str, object]) -> list[str]:
    """The tip's runs are `flows`; returns the commits asked for."""
    asked: list[str] = []
    monkeypatch.setattr(approvals, "commit_runs", lambda sha: asked.append(sha) or list(flows))
    return asked


@pytest.fixture(autouse=True)
def forge(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approvals, "red_base", REAL)
    monkeypatch.setattr(approvals, "required_checks", lambda base: {"test", "loop:approvals"})
    listing(monkeypatch, flow(8), flow(9))
    # the run's job ran its steps unless a test says otherwise
    monkeypatch.setattr(
        approvals,
        "run_jobs",
        lambda run: [{"conclusion": "failure", "steps": [{"name": "pytest"}]}],
    )


def test_a_red_latest_push_run_is_named_with_its_link(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks("FAILURE"))
    advice, refusals = approvals.red_base("main")
    assert refusals == [] and len(advice) == 1
    assert "main is red" in advice[0] and "`test`" in advice[0] and "actions/runs/9" in advice[0]


def test_a_green_latest_push_run_says_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks("SUCCESS"))
    assert approvals.red_base("main") == ([], [])


def test_a_run_that_failed_before_any_test_ran_is_advice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks("FAILURE"))
    monkeypatch.setattr(
        approvals, "run_jobs", lambda run: [{"conclusion": "cancelled", "steps": []}]
    )
    advice, refusals = approvals.red_base("main")
    assert refusals == [] and len(advice) == 1 and "no test ran" in advice[0]


def test_skipped_jobs_without_steps_are_not_pipeline_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#4135: a run with a failed job plus downstream skipped jobs (no steps) is red, not pipeline down."""
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks("FAILURE"))
    monkeypatch.setattr(
        approvals,
        "run_jobs",
        lambda run: [
            {"conclusion": "success", "steps": [{"name": "lint"}]},
            {"conclusion": "failure", "steps": [{"name": "pytest"}]},
            {"conclusion": "skipped", "steps": []},
        ],
    )
    assert approvals.pipeline_down(9) is False
    advice, refusals = approvals.red_base("main")
    assert refusals == [] and len(advice) == 1
    assert "main is red" in advice[0] and "no test ran" not in advice[0]


@pytest.mark.parametrize(
    "jobs",
    [
        [{"conclusion": "failure", "steps": []}],
        [{"conclusion": "failure", "steps": []}, {"conclusion": "skipped", "steps": []}],
        [{"conclusion": "timed_out", "steps": [{"name": "pytest"}]}],
        [{"conclusion": "startup_failure", "steps": [{"name": "init"}]}],
    ],
)
def test_non_skipped_broken_or_stepless_jobs_are_still_pipeline_down(
    monkeypatch: pytest.MonkeyPatch, jobs: list[dict[str, object]]
) -> None:
    """#4135: failure with no steps (alone or alongside skipped) and broken conclusions with steps still read as down."""
    monkeypatch.setattr(approvals, "run_jobs", lambda run: jobs)
    assert approvals.pipeline_down(9) is True


@pytest.mark.parametrize("event", ["issues", "issue_comment", "pull_request", "schedule"])
def test_a_red_run_of_a_non_push_event_says_nothing(
    monkeypatch: pytest.MonkeyPatch, event: str
) -> None:
    """#4861: an `issues`-event run on the base's tip (issue-lint) is not the base's push run."""
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks("FAILURE"))
    listing(monkeypatch, flow(event=event))
    assert approvals.red_base("main") == ([], [])


@pytest.mark.parametrize(
    ("status", "conclusion"),
    [("in_progress", None), ("queued", None), ("completed", "success"), ("completed", "skipped")],
)
def test_a_cancelled_push_run_a_newer_run_replaced_says_nothing(
    monkeypatch: pytest.MonkeyPatch, status: str, conclusion: str | None
) -> None:
    """#5050: concurrency cancelled it, and the newer run of its workflow speaks for the base."""
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks("CANCELLED"))
    listing(
        monkeypatch,
        flow(9, conclusion="cancelled"),
        flow(10, status=status, conclusion=conclusion),
    )
    assert approvals.red_base("main") == ([], [])


@pytest.mark.parametrize(
    "others",
    [
        [],
        [flow(8, conclusion="success")],
        [flow(10, workflow=2, conclusion="success")],
        [flow(10, conclusion="cancelled")],
    ],
    ids=["alone", "older-green", "another-workflow", "newer-red"],
)
def test_a_cancelled_push_run_nothing_replaced_is_named(
    monkeypatch: pytest.MonkeyPatch, others: list[dict[str, object]]
) -> None:
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks("CANCELLED"))
    listing(monkeypatch, flow(9, conclusion="cancelled"), *others)
    monkeypatch.setattr(
        approvals, "run_jobs", lambda run: [{"conclusion": "cancelled", "steps": []}]
    )
    advice, refusals = approvals.red_base("main")
    assert refusals == [] and len(advice) == 1
    assert "`test`" in advice[0] and "no test ran" in advice[0]


@pytest.mark.parametrize(
    "conclusion", ["FAILURE", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED"]
)
def test_a_newer_green_run_does_not_hide_a_failed_one(
    monkeypatch: pytest.MonkeyPatch, conclusion: str
) -> None:
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks(conclusion))
    listing(monkeypatch, flow(9), flow(10, conclusion="success"))
    advice, _ = approvals.red_base("main")
    assert len(advice) == 1 and "`test`" in advice[0]


@pytest.mark.parametrize(("conclusion", "lines"), [("FAILURE", 1), ("CANCELLED", 0)])
def test_a_check_outside_actions_needs_no_run_listing(
    monkeypatch: pytest.MonkeyPatch, conclusion: str, lines: int
) -> None:
    monkeypatch.setattr(
        approvals, "commit_checks", lambda ref: {"test": check(conclusion, "https://ci.test/1")}
    )
    asked = listing(monkeypatch)
    advice, _ = approvals.red_base("main")
    assert len(advice) == lines and asked == []


def test_the_runs_are_listed_once_and_only_for_a_red_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked = listing(monkeypatch, flow(8), flow(9))
    monkeypatch.setattr(
        approvals,
        "commit_checks",
        lambda ref: checks("SUCCESS") | {"loop:approvals": check("SUCCESS")},
    )
    assert approvals.red_base("main") == ([], [])
    assert asked == []
    two = {"lint": check("FAILURE", URL.replace("/9/", "/8/")), "test": check("FAILURE")}
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: two)
    monkeypatch.setattr(approvals, "required_checks", lambda base: set())
    assert len(approvals.red_base("main")[0]) == 2
    assert asked == ["a" * 40]


@pytest.mark.parametrize("conclusion", ["FAILURE", "CANCELLED"])
def test_an_unread_run_listing_is_said_not_swallowed(
    monkeypatch: pytest.MonkeyPatch, conclusion: str
) -> None:
    def down(sha: str) -> list[dict[str, object]]:
        raise subprocess.CalledProcessError(1, "gh")

    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks(conclusion))
    monkeypatch.setattr(approvals, "commit_runs", down)
    advice, _ = approvals.red_base("main")
    assert len(advice) == 1 and "could not be read" in advice[0]


def test_an_unreadable_forge_is_said_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    def down(ref: str) -> dict[str, dict[str, str]]:
        raise subprocess.CalledProcessError(1, "gh")

    monkeypatch.setattr(approvals, "commit_checks", down)
    advice, refusals = approvals.red_base("main")
    assert refusals == [] and "could not be read" in advice[0]


def merge_ready(
    monkeypatch: pytest.MonkeyPatch,
    *,
    required: set[str] | None = None,
    pr_checks: tuple[tuple[str, str], ...] = (),
) -> None:
    in_project(monkeypatch)
    monkeypatch.setattr(approvals, "required_checks", lambda base: required or set())
    monkeypatch.setattr(approvals, "project", lambda: (TRACKER, LOOP))
    pr = pull(reviews=(VERDICT,), checks=pr_checks, files=("app.py",))
    pr["closingIssuesReferences"]["nodes"] = [approved(1, "area:web", "kind:bug")]
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)


def test_check_merge_prints_a_red_base_and_still_passes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    merge_ready(monkeypatch)
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks("FAILURE"))
    assert approvals.main(["check", "merge", "7"]) == 0
    assert "main is red" in capsys.readouterr().out


def test_check_merge_prints_a_pipeline_down_base_and_still_passes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    merge_ready(monkeypatch, required={"test"}, pr_checks=(("test", "SUCCESS"),))
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks("FAILURE"))
    monkeypatch.setattr(
        approvals, "run_jobs", lambda run: [{"conclusion": "cancelled", "steps": []}]
    )
    # Green PR passes check merge while warning that main's pipeline was down
    assert approvals.main(["check", "merge", "7"]) == 0
    assert "no test ran" in capsys.readouterr().out

    # A PR whose own required check is red is still held (blocking stays on PR checks)
    merge_ready(monkeypatch, required={"test"}, pr_checks=(("test", "FAILURE"),))
    assert approvals.main(["check", "merge", "7"]) == approvals.WAITING
    out = capsys.readouterr().out
    assert "`test`" in out and "no test ran" in out


def test_land_prints_a_red_base_and_continues_when_pipeline_down(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks("FAILURE"))

    def stop(*_a: object, **_k: object) -> None:
        raise RuntimeError("past the red-base read")

    monkeypatch.setattr(approvals, "held_by", stop)
    with pytest.raises(RuntimeError, match="past the red-base read"):
        approvals.landing_here([], "main", 0, TRACKER, LOOP, rules={"test"}, ready=False)
    assert "main is red" in capsys.readouterr().out
    monkeypatch.setattr(
        approvals, "run_jobs", lambda run: [{"conclusion": "cancelled", "steps": []}]
    )
    with pytest.raises(RuntimeError, match="past the red-base read"):
        approvals.landing_here([], "main", 0, TRACKER, LOOP, rules={"test"}, ready=False)
    assert "no test ran" in capsys.readouterr().out


def test_a_failed_jobs_read_keeps_the_advice_already_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    both = {
        "lint": check("FAILURE", "https://github.com/o/r/actions/runs/8/job/1"),
        "test": check("FAILURE"),
    }
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: both)
    monkeypatch.setattr(approvals, "required_checks", lambda base: set())

    def jobs(run: int) -> list[dict[str, object]]:
        if run == 9:
            raise subprocess.CalledProcessError(1, "gh")
        return [{"conclusion": "cancelled", "steps": []}]

    monkeypatch.setattr(approvals, "run_jobs", jobs)
    advice, refusals = approvals.red_base("main")
    assert refusals == []
    assert any("no test ran" in line for line in advice)
    assert any("could not be read" in line for line in advice)
