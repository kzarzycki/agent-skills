"""A draft's head carries only CI's skipped runs, all finished, so the REST path (a cloud session) read it as settled and
kept it for KEPT seconds: once the PR went ready, by `land` or by hand, a waiting land kept reading the draft's skips
and never saw the ready PR's runs, while a fresh `land` enqueued at once (#4335). A head is kept only when no draft
skip still waits for its ready run."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest
from approvals_harness import approvals

github = approvals.github
HEAD = "b" * 40
SKIPPED_AT, READY_AT, STARTED_AT = (
    "2026-12-15T10:00:00Z",
    "2026-12-15T10:05:00Z",
    "2026-12-15T10:06:00Z",
)


class Runs:
    """The `gh` binary for one head's check reads: `runs` the check runs GitHub lists, each finished, under one
    workflow; counts the check-run reads."""

    def __init__(self) -> None:
        self.runs: list[dict[str, Any]] = [skip()]
        self.reads = 0

    def __call__(self, cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        path = " ".join(cmd[1:])
        if "rate_limit" in path:
            out = "5000 5000 0"
        elif "check-runs" in path:
            self.reads += 1
            out = "\n".join(json.dumps(run) for run in self.runs)
        elif "check-suites" in path:
            out = json.dumps({"id": 1, "status": "completed"})
        elif "actions/runs" in path:
            out = json.dumps({"check_suite_id": 1, "name": "ci", "status": "completed"})
        elif path.endswith("/status?per_page=100"):
            out = json.dumps({"statuses": [], "total_count": 0})
        else:
            raise AssertionError(cmd)
        return subprocess.CompletedProcess(cmd, 0, out, "")


def skip() -> dict[str, Any]:
    return {
        "name": "check",
        "status": "completed",
        "conclusion": "skipped",
        "started_at": SKIPPED_AT,
        "completed_at": SKIPPED_AT,
        "check_suite": {"id": 1},
    }


def ran() -> dict[str, Any]:
    return {
        "name": "check",
        "status": "completed",
        "conclusion": "success",
        "started_at": STARTED_AT,
        "completed_at": STARTED_AT,
        "check_suite": {"id": 1},
    }


@pytest.fixture
def hub(monkeypatch: pytest.MonkeyPatch) -> Runs:
    fake = Runs()
    monkeypatch.setattr(github.subprocess, "run", fake)
    monkeypatch.setattr(github, "wait_until", None)
    github.kept.clear()
    return fake


def conclusions(ready: str, draft: bool) -> list[str | None]:
    github.reads.clear()  # a round of land --wait starts with the run's read cache empty (read_afresh)
    nodes = github.rest_checks(HEAD, ready=ready, draft=draft)["contexts"]["nodes"]
    return [node.get("conclusion") for node in nodes]


@pytest.mark.parametrize("by", ["land", "hand"])
def test_a_draft_turned_ready_shows_its_ready_runs_to_the_next_round(hub: Runs, by: str) -> None:
    if by == "land":
        # land read the draft before it marked it ready: all its runs finished, the draft's skips
        assert conclusions("", draft=True) == ["SKIPPED"]
    # the round right after ready, CI not started yet: only the draft's skip, which waits for its ready run
    assert conclusions(READY_AT, draft=False) == ["SKIPPED"]
    hub.runs = [skip(), ran()]
    # the next round sees the ready PR's run, so land enqueues it
    assert conclusions(READY_AT, draft=False) == ["SKIPPED", "SUCCESS"]


def test_a_ready_head_whose_skips_each_have_a_ready_run_is_kept(hub: Runs) -> None:
    hub.runs = [skip(), ran()]
    conclusions(READY_AT, draft=False)
    conclusions(READY_AT, draft=False)
    assert hub.reads == 1  # #1771's quota saving holds once the ready runs finished


def test_a_head_that_was_never_a_draft_is_kept_with_a_skipped_job(hub: Runs) -> None:
    conclusions("", draft=False)  # a job skipped by its own `if:` on a PR that never was a draft
    conclusions("", draft=False)
    assert hub.reads == 1
