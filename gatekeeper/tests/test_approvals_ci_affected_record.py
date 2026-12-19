"""approvals.py: `land` (head_recorded) takes a passing CI `affected` job on the PR's exact head as that head's
affected-tests record when origin holds no `affected-tests --record` pass (#4702). Only a check run of the GitHub
Actions app, named as the project says, in the workflow it names, on that head, concluded success, counts."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest
from approvals_harness import (
    approvals,
    lands,  # noqa: F401
)
from test_approvals_land_record import (  # noqa: F401
    affected_line,
    narrowed,
    records,
)

WORKFLOW = ".github/workflows/loop-ci.yml"


@pytest.fixture
def ci(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The forge's answer for a head's check runs and workflow runs, set by each test; the defaults are one green
    `affected` job of the GitHub Actions app, in loop-ci.yml, on `head`."""
    state: dict[str, Any] = {"head": None, "run": {}, "workflow": {}}

    def rest(path: str) -> dict[str, Any]:
        head = state["head"]
        if "/check-runs" in path:
            run = {
                "name": "affected",
                "head_sha": head,
                "app": {"slug": "github-actions"},
                "conclusion": "success",
                "check_suite": {"id": 5},
                "html_url": "https://ci/run/1",
                **state["run"],
            }
            return {"check_runs": [run]}
        assert "/actions/runs" in path
        flow = {"head_sha": head, "path": WORKFLOW, "check_suite_id": 5, **state["workflow"]}
        return {"workflow_runs": [flow]}

    monkeypatch.setattr(approvals.github, "rest", rest)
    return state


def land_seven(lands: dict[str, Any], ci: dict[str, Any], **change: Any) -> tuple[int, str]:
    affected_line(lands)
    ci["head"] = lands["open"](7, {"7.txt": "7\n"})
    ci["run"] = change.get("run", {})
    ci["workflow"] = change.get("workflow", {})
    if "head" in change:
        ci["head"] = change["head"]
    code, lines = lands["land"]("7")
    return code, "\n".join(lines)


def test_a_green_ci_affected_job_on_the_head_lands(
    lands: dict[str, Any], records: dict[str, set[str]], ci: dict[str, Any]
) -> None:
    code, said = land_seven(lands, ci)
    assert code == 0, said
    assert lands["merged"]() == ["7"]


@pytest.mark.parametrize(
    "change",
    [
        {"run": {"conclusion": "failure"}},
        {"run": {"conclusion": "cancelled"}},
        {"run": {"conclusion": None}},
        {"head": "0" * 40},  # CI ran an older head
        {"run": {"app": {"slug": "some-other-app"}}},
        {"workflow": {"path": ".github/workflows/other.yml"}},
        {"run": {"name": "other-job"}},
    ],
    ids=["red", "cancelled", "running", "older-head", "foreign-app", "other-workflow", "other-job"],
)
def test_any_other_ci_run_is_refused_naming_the_ci_job(
    lands: dict[str, Any], records: dict[str, set[str]], ci: dict[str, Any], change: dict[str, Any]
) -> None:
    code, said = land_seven(lands, ci, **change)
    assert code == 1, said
    assert lands["merged"]() == []
    assert "run `approvals.py affected-tests --record` on that head" in said
    assert f"or a passing `affected` job of {WORKFLOW} on that head" in said


def test_a_check_run_for_another_sha_is_refused(
    lands: dict[str, Any], records: dict[str, set[str]], ci: dict[str, Any]
) -> None:
    """The run's own head_sha must be the PR's head, whatever the commit it was listed under."""
    code, said = land_seven(lands, ci, run={"head_sha": "1" * 40})
    assert code == 1, said


def test_a_workflow_run_of_another_sha_is_refused(
    lands: dict[str, Any], records: dict[str, set[str]], ci: dict[str, Any]
) -> None:
    code, said = land_seven(lands, ci, workflow={"head_sha": "2" * 40})
    assert code == 1, said


def test_a_forge_error_refuses_that_pr_not_the_batch(
    lands: dict[str, Any], records: dict[str, set[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No `actions:read` scope, a rate limit or Actions off: the CI read fails, so the PR is refused as with no run."""

    def fail(_path: str) -> Any:
        raise subprocess.CalledProcessError(1, "gh")

    monkeypatch.setattr(approvals.github, "rest", fail)
    affected_line(lands)
    lands["open"](7, {"7.txt": "7\n"})
    code, lines = lands["land"]("7")
    assert code == 1, lines
    assert lands["merged"]() == []


def test_the_project_names_its_own_workflow_and_job(
    lands: dict[str, Any], records: dict[str, set[str]], ci: dict[str, Any]
) -> None:
    policy = lands["work"] / ".gatekeeper.yml"
    policy.write_text(
        policy.read_text()
        + "land:\n  ci_affected_workflow: .github/workflows/t.yml\n  ci_affected_job: tests\n"
    )
    code, said = land_seven(
        lands, ci, run={"name": "tests"}, workflow={"path": ".github/workflows/t.yml"}
    )
    assert code == 0, said


def test_a_local_record_lands_with_no_ci_job(
    lands: dict[str, Any], records: dict[str, set[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    affected_line(lands)
    head = lands["open"](7, {"7.txt": "7\n"})
    records[head] = {narrowed(lands, head)}

    def never(_path: str) -> Any:
        raise AssertionError("a local record needs no CI read")

    monkeypatch.setattr(approvals.github, "rest", never)
    code, said = lands["land"]("7")
    assert code == 0, said


def test_a_project_with_no_affected_line_ignores_ci(
    lands: dict[str, Any], records: dict[str, set[str]], ci: dict[str, Any]
) -> None:
    """Without `checks.affected` the gate's record is the one read; CI's affected job stands in for nothing."""
    ci["head"] = lands["open"](7, {"7.txt": "7\n"})
    code, lines = lands["land"]("7")
    assert code == 1, lines
