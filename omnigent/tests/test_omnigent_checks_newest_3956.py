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


def outcome(monkeypatch: pytest.MonkeyPatch, *runs: dict[str, Any]) -> tuple[int, str] | None:
    answers = rest_answers()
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


@pytest.mark.parametrize(
    "other", [{"app": 2}, {"suite": 2}], ids=["another app", "another workflow"]
)
def test_a_pass_of_another_check_with_the_same_name_never_hides_a_failure(
    monkeypatch: pytest.MonkeyPatch, other: dict[str, int]
) -> None:
    """Two apps, or two workflows of one app, may each name a check `ci`: the newer one is not a re-run of the other."""
    got = outcome(monkeypatch, run(10, "ci", "failure"), run(20, "ci", "success", **other))
    assert got == (1, "PR #5 checks red: ci")
