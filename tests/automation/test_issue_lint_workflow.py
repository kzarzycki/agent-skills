"""issue-lint.yml (#3931): the soft-nudge issue linter's triggers, token scope and exit handling."""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "issue-lint.yml"
FORMS = ROOT / ".github" / "ISSUE_TEMPLATE"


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
        "contains(github.event.comment.body, '## Spec')",
        "!startsWith(github.event.comment.body, '<!-- issue-lint -->')",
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


def _job_runs(event_name: str, issue: dict, comment: dict | None = None) -> bool:
    """The job's `if:` evaluated on an event, its few operators translated to Python (only what this `if:` uses)."""
    (job,) = _workflow()["jobs"].values()
    # translate outside the quoted strings only, which may hold a `!` of their own
    pieces = re.split(r"('[^']*')", job["if"])
    for i in range(0, len(pieces), 2):
        piece = pieces[i].replace("!=", " NE ").replace("!", " not ").replace(" NE ", " != ")
        pieces[i] = piece.replace("&&", " and ").replace("||", " or ")
    expression = "".join(pieces)
    expression = re.sub(
        r"\bstartsWith\(", "_starts(", re.sub(r"\bcontains\(", "_contains(", expression)
    )

    def ns(value: object) -> object:
        return (
            SimpleNamespace(**{k: ns(v) for k, v in value.items()})
            if isinstance(value, dict)
            else value
        )

    event = {"issue": {"pull_request": None, **issue}}
    if comment is not None:
        event["comment"] = {"user": {"type": "User"}, **comment}
    github = ns({"event_name": event_name, "event": event})
    scope = {
        "github": github,
        "_starts": lambda text, prefix: (text or "").lower().startswith(prefix.lower()),
        "_contains": lambda text, part: part.lower() in (text or "").lower(),
    }
    return bool(eval(" ".join(expression.split()), {"__builtins__": {}}, scope))


SPEC = "## Spec\n\n## Problem\n..."


@pytest.mark.parametrize(
    ("body", "user_type", "pull_request", "runs"),
    [
        (SPEC, "User", None, True),
        ("> 🤖 AI-written, reviewed by the lead\n\n" + SPEC, "User", None, True),
        ("\n" + SPEC, "User", None, True),
        (SPEC + "\n\nThe bot keeps its `<!-- issue-lint -->` comment below.", "User", None, True),
        ("A plain comment, no spec.", "User", None, False),
        (SPEC, "User", {"url": "a PR"}, False),
        (SPEC, "Bot", None, False),
        ("<!-- issue-lint -->\n## Spec findings\n- SPEC-001", "User", None, False),
    ],
)
def test_the_job_runs_on_spec_comments_only(
    body: str, user_type: str, pull_request: dict | None, runs: bool
) -> None:
    issue = {"pull_request": pull_request}
    assert _job_runs("issue_comment", issue, {"body": body, "user": {"type": user_type}}) is runs


def test_the_job_runs_on_every_issue_event_but_never_a_prs() -> None:
    assert _job_runs("issues", {}) is True
    assert _job_runs("issues", {"pull_request": {"url": "a PR"}}) is False


def _issue_lint():
    path = ROOT / "gatekeeper" / "skills" / "gatekeeper" / "scripts" / "issue_lint.py"
    spec = importlib.util.spec_from_file_location("issue_lint_forms_test", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _render(form: str, answers: dict[str, str]) -> tuple[str, list[str]]:
    """A form's issue body as GitHub writes it: each field's label as `### <label>`, then its answer or
    `_No response_` (a textarea's prefilled `value` when left as is); and the labels the form sets."""
    data = yaml.safe_load((FORMS / form).read_text())
    parts = []
    for field in data["body"]:
        if field["type"] == "markdown":
            continue
        attributes = field["attributes"]
        answer = answers.get(field["id"], attributes.get("value", "").strip() or "_No response_")
        parts.append(f"### {attributes['label']}\n\n{answer}")
    return "\n\n".join(parts) + "\n", list(data.get("labels", []))


@pytest.mark.parametrize(
    ("form", "answers", "extra", "stage"),
    [
        (
            "bug.yml",
            {
                "component": "area:loop",
                "problem": "The board move fails.",
                "expected": "It moves.",
                "actual": "HTTP 422.",
                "repro": "loop.py release 12",
            },
            ["area:loop"],
            "intent",
        ),
        (
            "enhancement.yml",
            {"component": "area:loop", "problem": "Specs drift from the format."},
            [],
            "intent",
        ),
        (
            "enhancement.yml",
            {
                "component": "area:loop",
                "problem": "Specs drift from the format.",
                "solution": "Lint them.",
                "acceptance": "A drifted spec gets a sticky comment.",
            },
            ["area:loop"],
            "intent",
        ),
        (
            "spec.yml",
            {
                "component": "area:loop",
                "category": "kind:enhancement",
                "problem": "Specs drift.",
                "solution": "Lint them.",
                "acceptance": "### Before merge\n\n- A drifted spec fails the lint. Check: `tests/test_issue_lint.py`.\n\n"
                "### After merge\n\nnone",
                "out-of-scope": "Enforcing the format.",
            },
            ["kind:enhancement", "area:loop", "size:S"],
            "spec",
        ),
    ],
)
def test_each_issue_form_lints_clean_at_its_own_stage(
    form: str, answers: dict[str, str], extra: list[str], stage: str
) -> None:
    body, labels = _render(form, answers)
    result = _issue_lint().lint(
        f"A {form} filed through its form", body, [*labels, *extra], stage="auto"
    )
    assert result.stage == stage
    assert result.errors == [], result.errors
