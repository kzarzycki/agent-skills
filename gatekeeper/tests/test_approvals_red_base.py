"""approvals.py: `check merge` and `land` name the base's failed push run, refuse one that failed before any test
ran, and say nothing of a green one (#2565)."""

from __future__ import annotations

import contextlib
import subprocess
from typing import Any

import pytest
from approvals_harness import (
    LOOP,
    TRACKER,
    VERDICT,
    approvals,
    approved,
    lands,  # noqa: F401
    pull,
)
from test_approvals import in_project
from test_approvals_github_queue import labels_of, queue, run  # noqa: F401
from test_approvals_mergify_queue import land_statuses, mergify  # noqa: F401

REAL = approvals.red_base
URL = "https://github.com/o/r/actions/runs/9/job/1"


def checks(conclusion: str) -> dict[str, dict[str, str]]:
    return {
        "test": {"conclusion": conclusion, "url": URL},
        "loop:approvals": {"conclusion": "FAILURE", "url": "x"},
    }


@pytest.fixture(autouse=True)
def forge(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approvals, "red_base", REAL)
    monkeypatch.setattr(approvals, "required_checks", lambda base: {"test", "loop:approvals"})
    monkeypatch.setattr(approvals, "actions_enabled", lambda: True)
    monkeypatch.setattr(approvals, "head_recorded", lambda _pull: False)
    # the run's job ran its steps unless a test says otherwise
    monkeypatch.setattr(
        approvals,
        "run_jobs",
        lambda run: [{"conclusion": "failure", "steps": [{"name": "pytest"}], "runner_id": 1}],
    )


def test_a_red_latest_push_run_is_named_with_its_link(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks("FAILURE"))
    advice, refusals = approvals.red_base("main")
    assert refusals == [] and len(advice) == 1
    assert "main is red" in advice[0] and "`test`" in advice[0] and "actions/runs/9" in advice[0]


def test_a_green_latest_push_run_says_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks("SUCCESS"))
    assert approvals.red_base("main") == ([], [])


def test_a_run_that_failed_before_any_test_ran_is_a_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks("FAILURE"))
    monkeypatch.setattr(
        approvals, "run_jobs", lambda run: [{"conclusion": "cancelled", "steps": []}]
    )
    advice, refusals = approvals.red_base("main")
    assert advice == [] and "no test ran" in refusals[0]


def test_an_unreadable_forge_is_said_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    def down(ref: str) -> dict[str, dict[str, str]]:
        raise subprocess.CalledProcessError(1, "gh")

    monkeypatch.setattr(approvals, "commit_checks", down)
    advice, refusals = approvals.red_base("main")
    assert refusals == [] and "could not be read" in advice[0]


def merge_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    in_project(monkeypatch)
    monkeypatch.setattr(approvals, "required_checks", lambda base: set())
    monkeypatch.setattr(approvals, "project", lambda: (TRACKER, LOOP))
    pr = pull(reviews=(VERDICT,), checks=(), files=("app.py",))
    pr["closingIssuesReferences"]["nodes"] = [approved(1, "area:web", "kind:bug")]
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)


def test_check_merge_prints_a_red_base_and_still_passes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    merge_ready(monkeypatch)
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks("FAILURE"))
    assert approvals.main(["check", "merge", "7"]) == 0
    assert "main is red" in capsys.readouterr().out


def test_check_merge_refuses_a_base_that_failed_before_any_test(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    merge_ready(monkeypatch)
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: checks("FAILURE"))
    monkeypatch.setattr(
        approvals, "run_jobs", lambda run: [{"conclusion": "cancelled", "steps": []}]
    )
    assert approvals.main(["check", "merge", "7"]) == 1
    assert "no test ran" in capsys.readouterr().out


def test_land_prints_a_red_base_and_refuses_one_that_failed_before_any_test(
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
    with pytest.raises(approvals.Refused, match="no test ran"):
        approvals.landing_here([], "main", 0, TRACKER, LOOP, rules={"test"}, ready=False)


def test_a_failed_jobs_read_keeps_the_refusals_already_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    both = {
        "lint": {"conclusion": "FAILURE", "url": "https://github.com/o/r/actions/runs/8/job/1"},
        "test": {"conclusion": "FAILURE", "url": URL},
    }
    monkeypatch.setattr(approvals, "commit_checks", lambda ref: both)
    monkeypatch.setattr(approvals, "required_checks", lambda base: set())

    def jobs(run: int) -> list[dict[str, object]]:
        if run == 9:
            raise subprocess.CalledProcessError(1, "gh")
        return [{"conclusion": "cancelled", "steps": []}]

    monkeypatch.setattr(approvals, "run_jobs", jobs)
    advice, refusals = approvals.red_base("main")
    assert "no test ran" in refusals[0] and "could not be read" in advice[0]


# --- #4092: never-started base jobs, Actions disabled, and base break-glass ---


def _base_run(
    run_id: int = 9,
    conclusion: str = "cancelled",
    head_sha: str = "b" * 40,
    completed_at: str = "2026-10-01T12:00:00Z",
    repo: str = "kzarzycki/scratch-gate-revert",
) -> dict[str, object]:
    return {
        "id": run_id,
        "workflow_id": 5,
        "head_sha": head_sha,
        "status": "completed",
        "conclusion": conclusion,
        "event": "push",
        "completed_at": completed_at,
        "html_url": f"https://github.com/{repo}/actions/runs/{run_id}",
        "repository": {"full_name": repo},
        "head_repository": {"full_name": repo},
    }


def _approved_base_breakglass(
    monkeypatch: pytest.MonkeyPatch,
    pr: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    *,
    run_id: int = 9,
    owner: str = "octocat",
    conclusion: str = "cancelled",
    jobs: list[dict[str, Any]] | None = None,
    artifact: dict[str, Any] | None = None,
    override_project: bool = True,
) -> None:
    """Wire up a red base infra run and post + approve a `Scope: base` break-glass on `pr`."""
    head = str(pr["headRefOid"])
    monkeypatch.setattr(approvals, "writer", lambda login: login == owner)
    monkeypatch.setattr(approvals, "utcnow", lambda: approvals.parse_time("2026-10-02T00:00:00Z"))
    monkeypatch.setattr(
        approvals,
        "run_info",
        lambda rid: _base_run(rid, conclusion=conclusion),
    )
    monkeypatch.setattr(
        approvals,
        "run_jobs",
        lambda _rid: (
            jobs
            if jobs is not None
            else [
                {
                    "name": "qualify",
                    "conclusion": conclusion,
                    "steps": [{"name": "pytest"}],
                    "runner_id": 42,
                }
            ]
        ),
    )
    monkeypatch.setattr(approvals, "run_artifact", lambda _rid, _name: artifact)
    if override_project:
        monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
        monkeypatch.setattr(approvals, "project", lambda **_k: (TRACKER, LOOP))
        monkeypatch.setattr(approvals, "policy_from", lambda _base: contextlib.nullcontext())

        def _comment(_number: int, body: str) -> str:
            nodes = pr["comments"]["nodes"]
            nodes.append({"id": f"c{len(nodes)}", "author": {"login": owner}, "body": body})
            return f"https://example.test/7#c{len(nodes)}"

        monkeypatch.setattr(approvals, "comment", _comment)
    assert approvals.breakglass_proof(7, head, run_id, None, None, [], base_scope=True) == 0
    assert approvals.breakglass(7, head, "base job timed out", "2999-01-01T00:00:00Z") == 0
    hub[head][0]["creator"] = {"login": owner}


def test_never_started_base_jobs_count_as_no_ci_evidence_with_local_pass(
    mergify: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Jobs with 0 steps and no runner (e.g. billing block) count as no CI evidence in `check merge`, `land` (without
    pulling in bystanders), and `main_red` when a local gate pass is recorded; refused without a local gate pass, when
    a runner was assigned (`runner_id` or `runner_name`), or when a runner actually ran steps."""
    head7 = mergify["opened"](7)
    head8 = mergify["opened"](8)  # bystander PR: also green & verified, must not be landed
    pr7 = mergify["pulls"][7]
    mergify["checks"]["main"] = [run("qualify", "failure", 90)]
    billing_jobs = [{"conclusion": "failure", "steps": [], "runner_id": None, "runner_name": None}]
    monkeypatch.setattr(approvals, "run_jobs", lambda _run: billing_jobs)

    # Without a local gate pass: check merge, land, and main_red all refuse (and neither PR is queued)
    assert approvals.main(["check", "merge", "7"]) == 1
    assert "no test ran" in capsys.readouterr().out
    code, lines = mergify["land"]("7")
    assert code == 1 and any("no test ran" in line for line in lines), lines
    assert land_statuses(hub, head7) == [] and land_statuses(hub, head8) == []
    with pytest.raises(approvals.Refused, match="itself is red"):
        approvals.main_red("main", {"qualify"}, pull=pr7)

    # With a recorded local gate pass on PR #7's head: counts as no CI evidence (advice only)
    monkeypatch.setattr(approvals, "head_recorded", lambda p: p["number"] == 7)
    assert approvals.main(["check", "merge", "7"]) == 0
    out = capsys.readouterr().out
    assert "counts as no CI evidence" in out and "0 steps, no runner" in out

    # main_red also clears on never-started jobs + local gate pass
    approvals.main_red("main", {"qualify"}, pull=pr7)
    assert "counts as no CI evidence" in capsys.readouterr().out

    # CLI `land 7` (without --only) queues PR #7 and leaves bystander PR #8 unqueued
    code, lines = mergify["land"]("7")
    assert code == 0, lines
    assert any("counts as no CI evidence" in line for line in lines), lines
    assert land_statuses(hub, head7) == [("success", f"Queued for Mergify at {head7}")]
    assert "loop:queued" in labels_of(mergify, 7)
    assert land_statuses(hub, head8) == [] and "loop:queued" not in labels_of(mergify, 8)

    # 0 steps WITH a runner assigned (`runner_id` OR `runner_name`) is NOT never-started, even with local pass
    for assigned_job in (
        {"conclusion": "cancelled", "steps": [], "runner_id": 5, "runner_name": None},
        {"conclusion": "cancelled", "steps": [], "runner_id": None, "runner_name": "runner-5"},
    ):
        assert approvals.jobs_never_started([assigned_job]) is False
        monkeypatch.setattr(approvals, "run_jobs", lambda _run, job=assigned_job: [job])
        assert approvals.main(["check", "merge", "7"]) == 1
        assert "no test ran" in capsys.readouterr().out
        with pytest.raises(approvals.Refused, match="itself is red"):
            approvals.main_red("main", {"qualify"}, pull=pr7)

    # Multi-job run where one job ran tests and another was skipped is NOT never-started
    assert (
        approvals.jobs_never_started(
            [
                {"conclusion": "failure", "steps": [{"name": "pytest"}], "runner_id": 1},
                {"conclusion": "skipped", "steps": [], "runner_id": None, "runner_name": None},
            ]
        )
        is False
    )

    # A timed-out job that DID run on a runner is NOT waived by a local gate pass alone
    monkeypatch.setattr(
        approvals,
        "run_jobs",
        lambda _run: [{"conclusion": "timed_out", "steps": [{"name": "pytest"}], "runner_id": 42}],
    )
    assert approvals.main(["check", "merge", "7"]) == 1
    assert "no test ran" in capsys.readouterr().out


def test_actions_disabled_counts_as_no_ci_evidence_with_local_pass(
    mergify: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When GitHub Actions is disabled (`enabled: false`), a red pipeline-down base run counts as no CI evidence in
    `check merge`, `land` (without pulling in bystanders), and `main_red` with a recorded local gate pass; without a
    local pass or when permissions cannot be read, it fails closed."""
    head7 = mergify["opened"](7)
    head8 = mergify["opened"](8)  # bystander PR: must not be landed
    pr7 = mergify["pulls"][7]
    mergify["checks"]["main"] = [run("qualify", "cancelled", 90)]
    monkeypatch.setattr(
        approvals,
        "run_jobs",
        lambda _run: [{"conclusion": "cancelled", "steps": [{"name": "pytest"}], "runner_id": 42}],
    )
    monkeypatch.setattr(approvals, "actions_enabled", lambda: False)

    # Without local gate pass: check merge, land, and main_red refuse
    assert approvals.main(["check", "merge", "7"]) == 1
    out = capsys.readouterr().out
    assert "GitHub Actions is disabled" in out and "no local gate pass" in out
    code, lines = mergify["land"]("7")
    assert code == 1 and any("GitHub Actions is disabled" in line for line in lines), lines
    assert land_statuses(hub, head7) == [] and land_statuses(hub, head8) == []
    with pytest.raises(approvals.Refused, match="itself is red"):
        approvals.main_red("main", {"qualify"}, pull=pr7)

    # With local gate pass: check merge, main_red, and CLI `land 7` proceed (bystander #8 stays unqueued)
    monkeypatch.setattr(approvals, "head_recorded", lambda p: p["number"] == 7)
    assert approvals.main(["check", "merge", "7"]) == 0
    out = capsys.readouterr().out
    assert "GitHub Actions is disabled" in out and "counts as no CI evidence" in out

    approvals.main_red("main", {"qualify"}, pull=pr7)
    out = capsys.readouterr().out
    assert "GitHub Actions is disabled" in out and "counts as no CI evidence" in out

    code, lines = mergify["land"]("7")
    assert code == 0, lines
    assert any("GitHub Actions is disabled" in line for line in lines), lines
    assert land_statuses(hub, head7) == [("success", f"Queued for Mergify at {head7}")]
    assert "loop:queued" in labels_of(mergify, 7)
    assert land_statuses(hub, head8) == [] and "loop:queued" not in labels_of(mergify, 8)

    # Unreadable Actions permissions (None) fails closed even with a local gate pass
    monkeypatch.setattr(approvals, "actions_enabled", lambda: None)
    assert approvals.main(["check", "merge", "7"]) == 1
    assert "no test ran" in capsys.readouterr().out
    with pytest.raises(approvals.Refused, match="itself is red"):
        approvals.main_red("main", {"qualify"}, pull=pr7)

    # Direct unit test of github_adapter.actions_enabled()
    monkeypatch.setattr(approvals.github, "rest", lambda _path: {"enabled": False})
    assert approvals.github.actions_enabled() is False
    monkeypatch.setattr(approvals.github, "rest", lambda _path: {"enabled": True})
    assert approvals.github.actions_enabled() is True
    monkeypatch.setattr(approvals.github, "rest", lambda _path: {})
    assert approvals.github.actions_enabled() is None

    def _fail(_path: str) -> object:
        raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 403")

    monkeypatch.setattr(approvals.github, "rest", _fail)
    assert approvals.github.actions_enabled() is None


def test_base_breakglass_allows_land_on_infra_red_base(
    mergify: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An owner-approved `Scope: base` break-glass lets an all-green PR pass `check merge`, CLI `land` (scoped to
    covered PRs only, leaving bystanders unqueued), and `main_red` when the base is red from a CI infrastructure
    timeout/cancellation."""
    head7 = mergify["opened"](7)
    head8 = mergify["opened"](8)  # bystander PR: uncovered, must not piggyback
    pr7 = mergify["pulls"][7]
    mergify["checks"]["main"] = [run("qualify", "cancelled", 90)]
    monkeypatch.setattr(
        approvals,
        "run_jobs",
        lambda _run: [
            {
                "name": "qualify",
                "conclusion": "cancelled",
                "steps": [{"name": "pytest"}],
                "runner_id": 42,
            }
        ],
    )

    # Before break-glass: CLI `land 7` refuses and queues neither PR
    code, lines = mergify["land"]("7")
    assert code == 1 and any("no test ran" in line for line in lines), lines
    assert land_statuses(hub, head7) == [] and land_statuses(hub, head8) == []

    _approved_base_breakglass(
        monkeypatch, pr7, hub, run_id=9, conclusion="cancelled", override_project=False
    )

    # check merge exits 0 and prints the base break-glass line
    assert approvals.main(["check", "merge", "7"]) == 0
    out = capsys.readouterr().out
    assert "base break-glass approved by the owner" in out and "infra (no failed test ids)" in out

    # CLI `land 7` (without --only) queues PR #7 and leaves uncovered bystander PR #8 unqueued
    code, lines = mergify["land"]("7")
    assert code == 0, lines
    assert any("base break-glass approved by the owner" in line for line in lines), lines
    assert land_statuses(hub, head7) == [("success", f"Queued for Mergify at {head7}")]
    assert "loop:queued" in labels_of(mergify, 7)
    assert land_statuses(hub, head8) == [] and "loop:queued" not in labels_of(mergify, 8)

    # main_red in GitHub merge queue also honours the verified Scope: base break-glass
    approvals.main_red("main", {"qualify"}, pull=pr7)
    assert "base break-glass approved by the owner" in capsys.readouterr().out

    # breakglass_landed does NOT post a ruleset-bypass comment for a Scope: base PR merged by land
    before = len(mergify["comments"])
    approvals.breakglass_landed(pr7)
    assert len(mergify["comments"]) == before


def test_base_breakglass_refuses_non_infra_or_pr_own_red_check(
    monkeypatch: pytest.MonkeyPatch,
    hub: dict[str, list[dict[str, Any]]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Base break-glass refuses real test failures (failed test IDs or no CI-down job), refuses `--rerun`, refuses runs
    off base's tip, mismatched `Base:` names, and PR heads with neither green checks nor a local pass; never covers a
    PR's own red required check; and is voided when the PR head or the base's failing run changes."""
    merge_ready(monkeypatch)
    monkeypatch.setattr(approvals, "required_checks", lambda _base: {"test"})
    monkeypatch.setattr(approvals, "commit_checks", lambda _ref: checks("FAILURE"))
    monkeypatch.setattr(approvals, "writer", lambda login: login == "octocat")
    monkeypatch.setattr(approvals, "utcnow", lambda: approvals.parse_time("2026-10-02T00:00:00Z"))
    monkeypatch.setattr(approvals, "project", lambda **_k: (TRACKER, LOOP))
    monkeypatch.setattr(approvals, "policy_from", lambda _base: contextlib.nullcontext())

    pr = pull(reviews=(VERDICT,), checks=(("test", "SUCCESS"),), files=("app.py",))
    head = str(pr["headRefOid"])
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)

    # --rerun is refused with --base
    with pytest.raises(approvals.Refused, match="does not take --rerun"):
        approvals.breakglass_proof(7, head, 9, 12, None, [], base_scope=True)

    # Real test failure (failed test IDs in artifact) is refused even if a job timed out
    monkeypatch.setattr(approvals, "run_info", lambda rid: _base_run(rid, conclusion="failure"))
    monkeypatch.setattr(
        approvals,
        "run_jobs",
        lambda _rid: [
            {
                "name": "test",
                "conclusion": "timed_out",
                "steps": [{"name": "pytest"}],
                "runner_id": 42,
            }
        ],
    )
    monkeypatch.setattr(
        approvals, "run_artifact", lambda _rid, _name: {"failed": ["tests/test_a.py::test_fail"]}
    )
    assert approvals.breakglass_proof(7, head, 9, None, None, [], base_scope=True) == 1
    assert "failed 1 test(s)" in capsys.readouterr().out

    # No CI-down job is refused even with no failed test IDs
    monkeypatch.setattr(
        approvals,
        "run_jobs",
        lambda _rid: [
            {
                "name": "test",
                "conclusion": "failure",
                "steps": [{"name": "pytest"}],
                "runner_id": 42,
            }
        ],
    )
    monkeypatch.setattr(approvals, "run_artifact", lambda _rid, _name: None)
    assert approvals.breakglass_proof(7, head, 9, None, None, [], base_scope=True) == 1
    assert "shows no job down" in capsys.readouterr().out

    # Run off base's current tip (run 99 when main's tip failed run 9) is refused in breakglass_verify
    monkeypatch.setattr(
        approvals,
        "run_jobs",
        lambda _rid: [
            {
                "name": "test",
                "conclusion": "timed_out",
                "steps": [{"name": "pytest"}],
                "runner_id": 42,
            }
        ],
    )
    assert approvals.breakglass_proof(7, head, 99, None, None, [], base_scope=True) == 1
    assert "not a failing check run on `main`'s current tip" in capsys.readouterr().out

    # Proof naming another Base than the PR's base is refused in breakglass_verify
    wrong_base_proof = {
        "body": (
            f"{approvals.BREAKGLASS_PROOF}\n"
            f"Head: {head}\n"
            "Scope: base\n"
            "Base: release\n"
            "Failed-run: 9\n"
        )
    }
    proved = approvals.breakglass_verify(pr, LOOP, wrong_base_proof)
    assert any("names base `release`, not `main`" in line for line in proved.why), proved.why

    # PR head with neither green required checks nor a local gate/smoke pass is refused in breakglass_verify
    red_pr = pull(reviews=(VERDICT,), checks=(("test", "FAILURE"),), files=("app.py",))
    monkeypatch.setattr(approvals, "pull_request", lambda _n: red_pr)
    assert approvals.breakglass_proof(7, head, 9, None, None, [], base_scope=True) == 1
    assert "no green required checks or local gate pass on the PR head" in capsys.readouterr().out
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)

    # Now record a valid Scope: base break-glass for run 9
    monkeypatch.setattr(approvals, "commit_checks", lambda _ref: checks("TIMED_OUT"))
    _approved_base_breakglass(
        monkeypatch,
        pr,
        hub,
        run_id=9,
        conclusion="timed_out",
        jobs=[
            {
                "name": "test",
                "conclusion": "timed_out",
                "steps": [{"name": "pytest"}],
                "runner_id": 42,
            }
        ],
    )

    # Scope: base proof NEVER covers the PR's own red required check
    own_red = "PR #7: `test` is FAILURE on the head commit"
    covered = approvals.breakglass_cover(pr, LOOP, [own_red])
    assert covered.said == [] and any("Scope: base" in line for line in covered.lines)

    # Base moving to a different failing run (run 10) voids coverage
    other_run = {
        "test": {"conclusion": "TIMED_OUT", "url": "https://github.com/o/r/actions/runs/10/job/1"}
    }
    monkeypatch.setattr(approvals, "commit_checks", lambda _ref: other_run)
    _advice, refusals = approvals.red_base("main", LOOP, [pr])
    assert any("no test ran" in line for line in refusals)
    assert any("not `main`'s failing run 10" in line for line in refusals)

    # Pushing a new PR head voids coverage
    monkeypatch.setattr(approvals, "commit_checks", lambda _ref: checks("TIMED_OUT"))
    pr["headRefOid"] = "c" * 40
    _advice, refusals = approvals.red_base("main", LOOP, [pr])
    assert any("no test ran" in line for line in refusals)
