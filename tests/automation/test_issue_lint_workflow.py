"""issue-lint.yml: the soft-nudge issue linter's triggers, token scope and exit handling (#3931), and the PR text
linter's job (#5775)."""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "issue-lint.yml"
_SCRIPTS = ROOT / "gatekeeper" / "skills" / "gatekeeper" / "scripts"
_SPEC = importlib.util.spec_from_file_location("issue_lint_forms", _SCRIPTS / "issue_lint.py")
assert _SPEC is not None and _SPEC.loader is not None
issue_lint = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = issue_lint
_SPEC.loader.exec_module(issue_lint)


def _workflow() -> dict:
    return yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)


def _step() -> dict:
    job = _workflow()["jobs"]["lint"]
    return next(step for step in job["steps"] if "run" in step)


def test_it_runs_on_issue_events_and_spec_comments_with_a_minimal_token() -> None:
    workflow = _workflow()
    assert workflow["on"] == {
        "issues": {"types": ["opened", "edited", "labeled", "unlabeled"]},
        "issue_comment": {"types": ["created", "edited"]},
        "pull_request_target": {
            "types": ["opened", "edited", "reopened", "synchronize", "ready_for_review"]
        },
    }
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["lint"]
    assert job["permissions"] == {"contents": "read", "issues": "write"}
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


# --- the job's `if:`, evaluated the way Actions does (case-insensitive contains/startsWith, a missing property null)

_TOKEN = re.compile(r"'(?:[^']|'')*'|github(?:\.[\w-]+)+|&&|\|\||==|!=|!|[()]|,|\w+|\s+")


def _expr(text: str, event: dict) -> bool:
    def get(path: str) -> object:
        node: object = {
            "event_name": event.get("_name"),
            "repository": "octo/pack",
            "event": event,
        }
        for key in path.split(".")[1:]:
            node = node.get(key) if isinstance(node, dict) else None
        return node

    def text_of(value: object) -> str:
        return "" if value is None else str(value).lower()

    funcs = {
        "contains": lambda a, b: text_of(b) in text_of(a),
        "startsWith": lambda a, b: text_of(a).startswith(text_of(b)),
    }
    out: list[str] = []
    for token in _TOKEN.findall(text):
        if token.startswith("'"):
            out.append(repr(token[1:-1].replace("''", "'")))
        elif token.startswith("github."):
            out.append(f"get({token!r})")
        else:
            out.append({"&&": " and ", "||": " or ", "!": " not "}.get(token, token))
    return bool(eval("".join(out), {"get": get, **funcs}))  # the repo's own workflow text


def _comment(body: str, *, user_type: str = "User", pr: bool = False) -> dict:
    issue: dict = {"number": 7, **({"pull_request": {"url": "x"}} if pr else {})}
    return {
        "_name": "issue_comment",
        "issue": issue,
        "comment": {"body": body, "user": {"type": user_type}},
    }


SPEC = "## Spec\n\n## Problem\n\nx\n"


@pytest.mark.parametrize(
    ("event", "runs"),
    [
        (_comment(SPEC), True),
        (_comment("> 🤖 AI-generated by an agent\n\n" + SPEC), True),
        (_comment("\n" + SPEC), True),
        (_comment(SPEC + "\nThe bot keeps a `<!-- issue-lint -->` comment.\n"), True),
        (_comment("Looks good, ship it."), False),
        (_comment(SPEC, pr=True), False),
        (_comment(SPEC, user_type="Bot"), False),
        (_comment("<!-- issue-lint -->\nIssue lint (spec): passed\n## Spec mentioned\n"), False),
        ({"_name": "issues", "issue": {"number": 7}}, True),
        ({"_name": "issues", "issue": {"number": 7, "pull_request": {"url": "x"}}}, False),
    ],
)
def test_the_job_runs_on_issue_events_and_spec_comments_only(event: dict, runs: bool) -> None:
    assert _expr(_workflow()["jobs"]["lint"]["if"], event) is runs


def _pull(ref: str, repo: str | None = "octo/pack") -> dict:
    """A PR from branch `ref` of `repo`, None once its fork is deleted."""
    head = {"ref": ref, "repo": {"full_name": repo} if repo else None}
    return {"_name": "pull_request_target", "pull_request": {"number": 8, "head": head}}


@pytest.mark.parametrize(
    ("event", "runs"),
    [
        (_pull("feature"), True),
        (_pull("feature", "someone/pack"), True),
        (_pull("mergify/merge-queue/abc"), False),
        # a fork may name its branch as the queue does, and is linted all the same
        (_pull("mergify/merge-queue/abc", "someone/pack"), True),
        (_pull("mergify/merge-queue/abc", None), True),
        (_comment(SPEC), False),
        ({"_name": "issues", "issue": {"number": 7}}, False),
    ],
)
def test_the_pr_job_runs_on_a_pull_requests_events_alone(event: dict, runs: bool) -> None:
    jobs = _workflow()["jobs"]
    assert _expr(jobs["pr"]["if"], event) is runs
    assert not (runs and _expr(jobs["lint"]["if"], event))


def test_the_pr_job_lints_with_the_default_branchs_code_and_a_token_that_only_comments() -> None:
    """#5775: `pull_request_target` holds a write token, so nothing of the PR's head is checked out or run."""
    job = _workflow()["jobs"]["pr"]
    assert job["permissions"] == {
        "contents": "read",
        "issues": "read",
        "pull-requests": "write",
    }
    (checkout,) = (s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["ref"] == "${{ github.event.repository.default_branch }}"
    assert checkout["with"]["persist-credentials"] == "false"
    (step,) = (s for s in job["steps"] if "run" in s)
    assert step["env"]["PR"] == "${{ github.event.pull_request.number }}"
    assert "${{" not in step["run"]
    assert 'lint-pr "$PR" --post-comment' in step["run"]


# --- the issue forms' rendered bodies lint as what they file (#3931 F1)

FORMS = ROOT / ".github" / "ISSUE_TEMPLATE"


def _render(form: str, answers: dict[str, str]) -> tuple[str, list[str]]:
    """The body GitHub files for a form: each field `### <label>`, then its answer or `_No response_`."""
    data = yaml.safe_load((FORMS / form).read_text())
    parts = []
    for field in data["body"]:
        if field["type"] == "markdown":
            continue
        answer = answers.get(field["id"], "").strip() or "_No response_"
        if answer != "_No response_" and (lang := field["attributes"].get("render")):
            answer = f"```{lang}\n{answer}\n```"
        parts.append(f"### {field['attributes']['label']}\n\n{answer}")
    return "\n\n".join(parts), list(data.get("labels") or [])


BUG = {
    "component": "area:gatekeeper",
    "problem": "The lint command crashes on an empty body.",
    "expected": "It reports the empty body.",
    "actual": "A traceback.",
    "repro": "gatekeeper.py lint-issue 1",
}
ENHANCEMENT_MINIMAL = {"component": "area:loop", "problem": "The lead rereads the rules by hand."}
ENHANCEMENT_FULL = {
    **ENHANCEMENT_MINIMAL,
    "solution": "Let the linter own the format.",
    "acceptance": "A spec with a missing heading is reported.",
}
SPEC_FORM = {
    "component": "area:gatekeeper",
    "category": "kind:enhancement",
    "problem": "A spec's format is checked by hand.",
    "solution": "A linter checks the canonical headings.",
    "acceptance": (
        "### Before merge\n\n- A spec lacking Out of Scope is reported as SPEC-001. "
        "Check: `test_issue_lint`.\n\n### After merge\n\nnone"
    ),
    "out-of-scope": "Rewriting old issues.",
}


@pytest.mark.parametrize(
    ("form", "answers", "extra", "stage"),
    [
        ("bug.yml", BUG, [], "intent"),
        ("enhancement.yml", ENHANCEMENT_MINIMAL, [], "intent"),
        ("enhancement.yml", ENHANCEMENT_FULL, [], "intent"),
        ("spec.yml", SPEC_FORM, ["kind:enhancement", "area:gatekeeper", "size:S"], "spec"),
    ],
)
def test_each_issue_form_files_an_item_that_lints_clean_at_its_stage(
    form: str, answers: dict, extra: list, stage: str
) -> None:
    body, labels = _render(form, answers)
    result = issue_lint.lint(
        f"{form}: a form-filed example item", body, labels + extra, stage="auto"
    )
    assert result.stage == stage
    assert result.ok is True, [str(v) for v in result.violations]
