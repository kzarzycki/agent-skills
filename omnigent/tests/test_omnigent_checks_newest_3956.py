"""A PR's checks wait reads only the newest run of each check: a run a re-run or a newer run replaced stays on the
commit in GitHub's list, and it is history, not the PR's state (#3956). A fake GitHub answers through the real gh()."""

from typing import Any

import pytest
from test_omnigent_agent import omnigent_agent as oa
from test_wait_for_budget_1984 import HEAD, GitHub, rest_answers


def run(id: int, name: str, conclusion: str, app: int = 1, suite: int = 1) -> dict[str, Any]:
    return {
        "id": id,
        "name": name,
        "status": "completed",
        "conclusion": conclusion,
        "app": {"id": app},
        "check_suite": {"id": suite},
    }


def outcome(
    monkeypatch: pytest.MonkeyPatch, *runs: dict[str, Any], workflows: dict[int, int] | None = None
) -> tuple[int, str] | None:
    """``workflows`` maps a check suite to its workflow, as the head's workflow runs list them."""
    answers = rest_answers()
    answers[f"repos/o/r/actions/runs?head_sha={HEAD}&per_page=100"] = {
        "workflow_runs": [
            {"check_suite_id": suite, "workflow_id": wf} for suite, wf in (workflows or {}).items()
        ]
    }
    answers[f"repos/o/r/commits/{HEAD}/check-runs?per_page=100"] = {"check_runs": list(runs)}
    answers[f"repos/o/r/commits/{HEAD}/status"] = {"statuses": []}
    GitHub(monkeypatch, answers, {})
    return oa.pr_outcome(5, "checks", 30)


def test_a_cancelled_run_a_newer_passing_run_replaced_leaves_the_pr_green(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # the newer run is listed first, as GitHub lists the newest first
    got = outcome(
        monkeypatch,
        run(30, "push", "skipped"),
        run(31, "rerun", "success"),
        run(20, "push", "cancelled"),
        run(21, "rerun", "cancelled"),
        run(10, "lint", "success"),
    )
    assert got == (0, "PR #5 checks green (3)")


@pytest.mark.parametrize("newest", ["cancelled", "failure"])
def test_a_checks_newest_run_that_did_not_pass_is_red(
    monkeypatch: pytest.MonkeyPatch, newest: str
) -> None:
    got = outcome(monkeypatch, run(10, "push", "success"), run(20, "push", newest))
    assert got == (1, "PR #5 checks red: push")


def test_a_pass_of_another_apps_check_with_the_same_name_never_hides_a_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two apps may each name a check `ci`: the newer one is not a re-run of the other."""
    got = outcome(monkeypatch, run(10, "ci", "failure"), run(20, "ci", "success", app=2))
    assert got == (1, "PR #5 checks red: ci")


def test_a_newer_run_of_the_workflow_replaces_the_old_in_its_own_suite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every run of a workflow is a check suite of its own, so a newer run replaces the old across suites."""
    got = outcome(
        monkeypatch,
        run(10, "push", "cancelled", suite=1),
        run(20, "push", "success", suite=2),
        workflows={1: 7, 2: 7},
    )
    assert got == (0, "PR #5 checks green (1)")


@pytest.mark.parametrize(
    "workflows",
    [{1: 7, 2: 8}, {}, {1: 7}],
    ids=["two workflows", "no workflow runs", "one unknown"],
)
def test_a_pass_of_another_workflows_check_with_the_same_name_never_hides_a_failure(
    monkeypatch: pytest.MonkeyPatch, workflows: dict[int, int]
) -> None:
    """Two workflows of one app may each name a job `ci`; a suite whose workflow is not known stays apart, so it
    reads red rather than green."""
    got = outcome(
        monkeypatch,
        run(10, "ci", "failure", suite=1),
        run(20, "ci", "success", suite=2),
        workflows=workflows,
    )
    assert got == (1, "PR #5 checks red: ci")
