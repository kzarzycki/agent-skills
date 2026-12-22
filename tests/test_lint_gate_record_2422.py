"""check-fast proves the lint a commit hook may never have run, and CI skips its lint only on that proof (#2422)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

REPOSITORY = Path(__file__).resolve().parents[1]
SKILL = REPOSITORY / "loop/skills/engineering-loop"
WORKFLOW = yaml.safe_load((REPOSITORY / ".github/workflows/engineering-ci.yml").read_text())


def run(
    cwd: Path, *command: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, **(env or {})},
    )


@pytest.fixture(scope="module")
def checkout(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A clone of this repository with this working tree's mise.toml and no git hook installed."""
    clone = tmp_path_factory.mktemp("clone") / "repo"
    done = run(
        REPOSITORY,
        "git",
        "clone",
        "-q",
        "--template=",
        str(REPOSITORY),
        str(clone),
        env={"GIT_CONFIG_GLOBAL": str(poisoned_config(tmp_path_factory.mktemp("poison")))},
    )
    assert done.returncode == 0, done.stderr
    (clone / "mise.toml").write_text((REPOSITORY / "mise.toml").read_text())
    run(clone, "mise", "trust", "-q", ".")
    run(
        clone,
        "git",
        "-c",
        "user.email=t@example.com",
        "-c",
        "user.name=t",
        "commit",
        "-qam",
        "mise.toml",
    )
    hooks = clone / ".git" / "hooks"
    assert (
        not [p for p in hooks.iterdir() if not p.name.endswith(".sample")]
        if hooks.is_dir()
        else True
    )
    return clone


def poisoned_config(folder: Path) -> Path:
    """A global git config whose `init.templatedir` holds a pre-commit hook, as some hosts have."""
    (folder / "template" / "hooks").mkdir(parents=True)
    (folder / "template" / "hooks" / "pre-commit").write_text("#!/bin/sh\n")
    config = folder / "gitconfig"
    config.write_text(f"[init]\n\ttemplatedir = {folder / 'template'}\n")
    return config


def check_fast(clone: Path, base: str) -> subprocess.CompletedProcess[str]:
    env = {"GATE_BASE": base, "UV_PROJECT_ENVIRONMENT": str(REPOSITORY / ".venv")}
    return run(clone, "mise", "run", "check-fast", env=env)


def commit_on_top(clone: Path, name: str, text: str) -> str:
    """Commit one file, without a hook, and return the commit it sits on."""
    base = run(clone, "git", "rev-parse", "HEAD").stdout.strip()
    path = clone / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    run(clone, "git", "add", "-A")
    done = run(
        clone, "git", "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "x"
    )
    assert done.returncode == 0, done.stderr
    return base


@pytest.mark.parametrize(
    ("name", "text", "said"),
    [
        ("tools/zz_lint_2422.py", "import os\n", "F401"),
        ("engineering/changelog.d/not-an-issue.md", "- a change\n", "not-an-issue"),
        ("docs/zz_whitespace_2422.md", "a line \n", "trailing whitespace"),
    ],
    ids=["python lint error", "invalid changelog.d entry", "changed-file whitespace"],
)
@pytest.mark.timeout(
    300
)  # the module fixture clones the whole repository: over the 60 s default on a loaded host (#4477)
def test_check_fast_fails_with_no_hook_installed(
    checkout: Path, name: str, text: str, said: str
) -> None:
    base = commit_on_top(checkout, name, text)
    done = check_fast(checkout, base)
    run(checkout, "git", "reset", "-q", "--hard", base)
    assert done.returncode != 0 and said in done.stdout + done.stderr


def steps(job: str) -> list[dict[str, Any]]:
    return WORKFLOW["jobs"][job]["steps"]


def test_the_lint_job_skips_lint_changed_only_on_a_record() -> None:
    lint = steps("lint")
    record = next(s for s in lint if s.get("id") == "record")
    assert record["run"] == 'python3 tools/pr_head_record.py "$HEAD_SHA"'
    assert record["env"]["HEAD_SHA"] == "${{ github.event.pull_request.head.sha }}"
    changed = [s for s in lint if "mise run lint-changed" in s.get("run", "")]
    assert len(changed) == 1
    # fail-closed: it runs unless the record step said recorded=true, and the record step cannot fail the job
    assert changed[0]["if"] == "steps.record.outputs.recorded != 'true'"
    assert lint.index(record) < lint.index(changed[0])
    assert "continue-on-error" not in record


def test_no_ci_step_runs_the_removed_session_check() -> None:
    """`check session` left the gatekeeper with the rest of its agent bookkeeping (#4679): no workflow runs it."""
    workflows = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    for workflow in workflows.glob("*.yml"):
        assert "check session" not in workflow.read_text(), workflow.name


def test_qualify_skips_the_whitespace_check_on_a_record() -> None:
    step = next(s for s in steps("qualify") if s.get("name") == "Check changed-file whitespace")
    assert "steps.record.outputs.recorded != 'true'" in step["if"]


def test_check_fast_is_a_strict_superset_of_lint_changed() -> None:
    import tomllib

    tasks = tomllib.loads((REPOSITORY / "mise.toml").read_text())["tasks"]
    fast, changed = tasks["check-fast"]["run"], tasks["lint-changed"]["run"]
    assert (
        "mise run lint\n" in fast
    )  # the whole-repo ruff check and format check, wider than the changed files
    assert (
        "tools.capability_pack.cli changelog-check" in fast
        and "tools.capability_pack.cli changelog-check" in changed
    )
    assert 'git diff --check "$base"...HEAD' in fast and "GATE_BASE:-origin/main" in fast


def test_the_loop_docs_state_the_tiers_and_assume_no_commit_hook() -> None:
    skill = (SKILL / "SKILL.md").read_text()
    worker = (SKILL / "worker.md").read_text()
    rules = (SKILL / "references/check-rules.md").read_text()
    for tier in (
        "pre-commit",
        "pre-push",
        "local-ci --record",
        "affected-tests --record",
        "gate-record",
    ):
        assert tier in skill
    assert "strict superset" in skill and "fail-closed" in skill
    assert "strict superset" in rules and "fail-closed" in rules
    assert "always cover lint" in skill and "never assume a commit hook ran lint" in worker
    assert "ran no commit hook" not in rules and "skips the commit hook" not in worker
