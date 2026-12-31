"""`job_log` asks gh to print terminal escapes, and drops the flag only for a gh that does not know it (#5768)."""

from __future__ import annotations

import subprocess

import pytest
from approvals_harness import approvals

FLAG = "--allow-escape-sequences"
UNKNOWN = f"unknown flag: {FLAG}\n\nUsage:  gh api <endpoint> [flags]"


@pytest.fixture
def gh(monkeypatch: pytest.MonkeyPatch):
    """gh's subprocess: each call kept in `calls`; one whose flags hit `errors` fails with that stderr."""
    calls: list[list[str]] = []
    errors: dict[bool, str] = {}

    def run(cmd, **_):
        calls.append(cmd)
        if stderr := errors.get(FLAG in cmd):
            raise subprocess.CalledProcessError(1, cmd, "", stderr)
        return subprocess.CompletedProcess(cmd, 0, "the log", "")

    monkeypatch.setattr(subprocess, "run", run)
    return calls, errors


def test_job_log_passes_the_flag(gh) -> None:
    calls, _ = gh
    assert approvals.job_log(7) == "the log"
    assert [FLAG in c for c in calls] == [True]


def test_an_older_gh_is_asked_once_more_without_it(gh) -> None:
    calls, errors = gh
    errors[True] = UNKNOWN
    assert approvals.job_log(7) == "the log"
    assert [FLAG in c for c in calls] == [True, False]


@pytest.mark.parametrize(
    "stderr",
    ["gh: Not Found (HTTP 404)", "gh: Forbidden (HTTP 403)", "error connecting to api.github.com"],
)
def test_another_failure_is_not_retried(gh, stderr: str) -> None:
    calls, errors = gh
    errors[True] = stderr
    with pytest.raises(subprocess.CalledProcessError) as raised:
        approvals.job_log(7)
    assert raised.value.stderr == stderr
    assert len(calls) == 1
