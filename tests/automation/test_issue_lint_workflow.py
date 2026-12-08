"""issue-lint.yml (#3931): the soft-nudge issue linter's triggers, token scope and exit handling."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "issue-lint.yml"


def _workflow() -> dict:
    return yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)


def _step() -> dict:
    (job,) = _workflow()["jobs"].values()
    return next(step for step in job["steps"] if "run" in step)


def test_it_runs_on_issue_events_and_spec_comments_with_a_minimal_token() -> None:
    workflow = _workflow()
    assert workflow["on"] == {
        "issues": {"types": ["opened", "edited", "labeled", "unlabeled"]},
        "issue_comment": {"types": ["created", "edited"]},
    }
    assert workflow["permissions"] == {"contents": "read", "issues": "write"}
    (job,) = workflow["jobs"].values()
    # a PR's comments, the sticky comment itself and a bot's comment never run it
    for guard in (
        "!github.event.issue.pull_request",
        "startsWith(github.event.comment.body, '## Spec')",
        "!contains(github.event.comment.body, '<!-- issue-lint -->')",
        "github.event.comment.user.type != 'Bot'",
    ):
        assert guard in job["if"]
    step = _step()
    # the issue number reaches the script through env, never interpolated into it
    assert step["env"]["ISSUE_NUMBER"] == "${{ github.event.issue.number }}"
    assert "${{" not in step["run"]
    assert 'lint-issue "$ISSUE_NUMBER" --stage auto --post-comment' in step["run"]


LINTED = "lint-issue #7 (spec): 2 error(s), 0 warning(s)\nlint-issue #7: sticky comment updated\n"


@pytest.mark.parametrize(
    ("printed", "code", "passes"),
    [
        (
            "lint-issue #7 (spec): 0 error(s), 0 warning(s)\nlint-issue #7: sticky comment created\n",
            0,
            True,
        ),
        (LINTED, 1, True),  # findings posted: a nudge, not a red run
        (
            "HTTP 401: Bad credentials\n",
            1,
            False,
        ),  # gatekeeper.py's refusal exits 1 too, but linted nothing
        (
            "lint-issue #7 (spec): 2 error(s), 0 warning(s)\nHTTP 403: forbidden\n",
            1,
            False,
        ),  # never posted
        (
            "lint-issue #8 (spec): 1 error(s), 0 warning(s)\nlint-issue #8: sticky comment updated\n",
            1,
            False,
        ),
        (LINTED, 2, False),
        (
            "lint-issue #7: sticky comment updated\n",
            1,
            False,
        ),  # a comment line alone is no lint run
    ],
)
def test_only_a_lint_that_ran_and_posted_its_findings_stays_green(
    tmp_path: Path, printed: str, code: int, passes: bool
) -> None:
    fake = tmp_path / "uv"
    (tmp_path / "out").write_text(printed)
    fake.write_text(f"#!/bin/sh\ncat {tmp_path / 'out'}\nexit {code}\n")
    fake.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "ISSUE_NUMBER": "7"}

    run = subprocess.run(
        ["bash", "-c", _step()["run"]], env=env, check=False, capture_output=True, text=True
    )

    assert (run.returncode == 0) is passes, run.stdout
    assert ("::error" in run.stdout) is not passes
    assert printed.splitlines()[0] in run.stdout
