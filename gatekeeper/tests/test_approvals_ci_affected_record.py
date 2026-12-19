"""approvals.py: `land` (head_recorded, shared with `check merge`) accepts a passing run of the project's CI `affected`
job on the PR's exact head as that head's affected-tests record, when origin holds no `affected-tests --record` pass
(#4702). The job is a check run of the GitHub Actions app from the named workflow file and job name."""

from __future__ import annotations

from typing import Any

import pytest
from approvals_harness import approvals

# conftest.py's autouse `_land_heads_recorded` stubs approvals.head_recorded to True, so the real read is taken here
HEAD_RECORDED = approvals.head_recorded

HEAD = "a" * 40
OLDER = "b" * 40
WORKFLOW = ".github/workflows/loop-ci.yml"
PULL = {"number": 7, "headRefOid": HEAD, "baseRefName": "main"}


def check_run(**given: Any) -> dict[str, Any]:
    run = {
        "name": "affected",
        "head_sha": HEAD,
        "conclusion": "success",
        "app": {"slug": "github-actions"},
        "details_url": "https://github.com/o/r/actions/runs/11/job/22",
    }
    return run | given


@pytest.fixture
def ci(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A narrowed project whose head has no local record: `runs` are the head's check runs, `workflows` each workflow
    run's (id -> file), `local` whether origin holds the `affected-tests --record` pass."""
    state: dict[str, Any] = {
        "runs": [],
        "workflows": {"11": WORKFLOW},
        "local": False,
        "policy": "",
    }

    def gate_record(_head: str, _words: list[str]) -> int:
        print("no record" if not state["local"] else "recorded")
        return 0 if state["local"] else 1

    def rest_pages(path: str, items: str = ".[]") -> list[Any]:
        assert path.startswith(f"commits/{HEAD}/check-runs") and items == ".check_runs[]"
        return state["runs"]

    def rest(path: str) -> dict[str, Any]:
        number = path.rsplit("/", 1)[1]
        return {"head_sha": state.get("run_head", HEAD), "path": state["workflows"][number]}

    monkeypatch.setattr(approvals, "narrowing", lambda text=None: "true")
    monkeypatch.setattr(approvals, "merge_base_of", lambda *_: "c" * 40)
    monkeypatch.setattr(approvals, "tests_record_words", lambda *_: ["true", "(narrowed)"])
    monkeypatch.setattr(approvals, "gate_record", gate_record)
    monkeypatch.setattr(
        approvals, "project", lambda **_: (None, approvals.Policy(state["policy"] or "\n"))
    )
    monkeypatch.setattr(approvals.github, "rest_pages", rest_pages)
    monkeypatch.setattr(approvals.github, "rest", rest)
    return state


def refusal(capsys: Any) -> str:
    return capsys.readouterr().out


def test_ci_affected_record_a_green_job_on_the_exact_head_lands(ci: dict[str, Any]) -> None:
    ci["runs"] = [check_run()]
    assert HEAD_RECORDED(PULL)


def test_ci_affected_record_a_local_record_lands_with_no_ci_job(ci: dict[str, Any]) -> None:
    ci["local"], ci["runs"] = True, []
    assert HEAD_RECORDED(PULL)


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out", None])
def test_ci_affected_record_a_red_cancelled_or_pending_job_is_refused_naming_the_ci_job(
    ci: dict[str, Any], capsys: Any, conclusion: str | None
) -> None:
    ci["runs"] = [check_run(conclusion=conclusion)]
    assert not HEAD_RECORDED(PULL)
    said = refusal(capsys)
    assert "approvals.py affected-tests --record" in said
    assert f"CI's `affected` job ({WORKFLOW}) pass on that exact head" in said


def test_ci_affected_record_a_job_on_an_older_head_is_refused(ci: dict[str, Any]) -> None:
    ci["runs"] = [check_run(head_sha=OLDER)]
    assert not HEAD_RECORDED(PULL)


def test_ci_affected_record_a_workflow_run_of_another_head_is_refused(
    ci: dict[str, Any],
) -> None:
    ci["runs"], ci["run_head"] = [check_run()], OLDER
    assert not HEAD_RECORDED(PULL)


def test_ci_affected_record_a_check_with_the_name_from_another_app_is_refused(
    ci: dict[str, Any],
) -> None:
    ci["runs"] = [check_run(app={"slug": "some-bot"})]
    assert not HEAD_RECORDED(PULL)


def test_ci_affected_record_a_job_from_another_workflow_is_refused(ci: dict[str, Any]) -> None:
    ci["workflows"]["11"] = ".github/workflows/other.yml"
    ci["runs"] = [check_run()]
    assert not HEAD_RECORDED(PULL)


def test_ci_affected_record_a_workflow_path_with_a_ref_suffix_still_matches(
    ci: dict[str, Any],
) -> None:
    ci["workflows"]["11"] = f"{WORKFLOW}@refs/pull/7/merge"
    ci["runs"] = [check_run()]
    assert HEAD_RECORDED(PULL)


def test_ci_affected_record_a_job_with_another_name_is_refused(ci: dict[str, Any]) -> None:
    ci["runs"] = [check_run(name="check")]
    assert not HEAD_RECORDED(PULL)


def test_ci_affected_record_a_run_with_no_workflow_run_url_is_refused(ci: dict[str, Any]) -> None:
    ci["runs"] = [check_run(details_url=None)]
    assert not HEAD_RECORDED(PULL)


def test_ci_affected_record_the_policy_names_its_own_workflow_and_job(
    ci: dict[str, Any], capsys: Any
) -> None:
    ci["policy"] = "land:\n  ci_affected:\n    workflow: .github/workflows/ci.yml\n    job: tests\n"
    ci["workflows"]["11"] = ".github/workflows/ci.yml"
    ci["runs"] = [check_run(name="tests")]
    assert HEAD_RECORDED(PULL)
    # the template's names no longer count
    ci["workflows"]["11"] = WORKFLOW
    ci["runs"] = [check_run()]
    assert not HEAD_RECORDED(PULL)
    assert "CI's `tests` job (.github/workflows/ci.yml)" in refusal(capsys)


def test_ci_affected_record_a_policy_naming_only_the_job_keeps_the_template_workflow(
    ci: dict[str, Any],
) -> None:
    ci["policy"] = "land:\n  ci_affected:\n    job: tests\n"
    ci["runs"] = [check_run(name="tests")]
    assert HEAD_RECORDED(PULL)


def test_ci_affected_record_a_project_without_checks_affected_reads_no_ci_job(
    ci: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    """The gate's record is the one there: CI's narrowed job stands in for nothing."""
    monkeypatch.setattr(approvals, "narrowing", lambda text=None: None)
    ci["runs"] = [check_run()]
    assert not HEAD_RECORDED(PULL)
    said = refusal(capsys)
    assert "local-ci --record" in said and "CI's" not in said


@pytest.mark.parametrize(
    "text", ["land:\n  ci_affected: tests\n", "land:\n  ci_affected:\n    job: 3\n"]
)
def test_ci_affected_record_a_malformed_policy_key_is_refused(text: str) -> None:
    with pytest.raises(approvals.Refused, match="ci_affected"):
        approvals.settings(approvals.Policy(text), strict=True)
