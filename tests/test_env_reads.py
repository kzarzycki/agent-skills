"""A test sees the same environment wherever it runs, and a new environment read is decided when it is written (#2455).

The merge queue's CI sets `GITHUB_HEAD_REF=mergify/merge-queue/<id>`, which tools/affected_tests.py reads to pick its
queue policy; tests inherited it and failed in the queue only (#2449). The root conftest clears the runner's variables
(tools/test_env.py), and a variable product code reads by literal name must be named there as cleared or host-neutral.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools import test_env

ROOT = Path(__file__).resolve().parents[1]


def env_reads(source: str) -> set[str]:
    """The environment variables `source` reads by literal name: `os.environ.get("X")`, `os.environ["X"]`,
    `os.getenv("X")`, `"X" in os.environ` (and the same through any name that holds an environ)."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        name = None
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            holder = ast.unparse(node.func.value)
            if (node.func.attr in ("get", "pop", "setdefault") and "environ" in holder) or (
                node.func.attr == "getenv" and holder == "os"
            ):
                name = node.args[0].value
        elif (
            isinstance(node, ast.Subscript)
            and "environ" in ast.unparse(node.value)
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, str)
        ):
            name = node.slice.value
        elif (
            isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Constant)
            and isinstance(node.left.value, str)
            and any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops)
            and any("environ" in ast.unparse(c) for c in node.comparators)
        ):
            name = node.left.value
        if name:
            found.add(name)
    return found


def product_files() -> list[Path]:
    """The code a test runs against: `tools/` and each package's skill `scripts/`, never their tests."""
    files = [*(ROOT / "tools").rglob("*.py"), *ROOT.glob("*/skills/*/scripts/**/*.py")]
    return sorted(
        f
        for f in files
        if "tests" not in f.relative_to(ROOT).parts
        and not f.relative_to(ROOT).parts[0].startswith(".")
    )


def uncovered(runner: tuple[str, ...] = test_env.RUNNER) -> dict[str, list[str]]:
    """Each variable product code reads by name that is neither cleared for tests nor host-neutral, with its files."""
    missing: dict[str, list[str]] = {}
    for path in product_files():
        for name in env_reads(path.read_text()):
            if name in runner or (test_env.covered(name) and name not in test_env.RUNNER):
                continue
            missing.setdefault(name, []).append(str(path.relative_to(ROOT)))
    return missing


def test_the_scan_reads_every_form_of_a_literal_environment_read() -> None:
    source = (
        "import os\n"
        "a = os.environ.get('A')\nb = os.environ['B']\nc = os.getenv('C', 'x')\nd = 'D' in os.environ\n"
        "e = env.get('not-environ')\nf = os.environ.get(name)\n"
    )
    assert env_reads(source) == {"A", "B", "C", "D"}


def test_every_variable_product_code_reads_is_cleared_for_tests_or_listed_host_neutral() -> None:
    assert uncovered() == {}, (
        "name each in tools/test_env.py: RUNNER/SESSION to clear it, HOST_NEUTRAL to leave it"
    )


def test_the_queue_variable_the_selector_reads_is_cleared_for_tests() -> None:
    """Drop GITHUB_HEAD_REF from the cleared list and the selector's read is no longer covered: the check fails."""
    assert "GITHUB_HEAD_REF" in env_reads((ROOT / "tools/affected_tests.py").read_text())
    without = tuple(v for v in test_env.RUNNER if v != "GITHUB_HEAD_REF")
    assert "GITHUB_HEAD_REF" in uncovered(without)


def test_the_runner_variables_the_queue_sets_are_cleared() -> None:
    assert {"GITHUB_HEAD_REF", "GATE_IN_QUEUE", "GITHUB_EVENT_NAME", "GITHUB_ACTIONS"} <= set(
        test_env.RUNNER
    )


GIT_REPO_VARIABLES = (
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_WORK_TREE",
)


def test_git_repo_variables_are_gone_inside_a_test() -> None:
    """Run by the next test with a hook's variables set; alone it proves nothing."""
    assert [v for v in GIT_REPO_VARIABLES if v in os.environ] == []


def test_a_test_started_by_a_git_hook_does_not_see_the_hooks_repository(tmp_path: Path) -> None:
    """#4355: a pre-push hook in a linked worktree exports GIT_DIR and GIT_INDEX_FILE; a test that ran `git commit` in
    its temp repo then committed into the pushing repo. The same one test, started with those variables set, sees none."""
    outer = tmp_path / "outer"
    subprocess.run(["git", "init", "-q", str(outer)], check=True)
    env = {
        **os.environ,
        "GIT_DIR": str(outer / ".git"),
        "GIT_INDEX_FILE": str(outer / ".git" / "index"),
    }
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-n",
            "0",
            f"{__file__}::test_git_repo_variables_are_gone_inside_a_test",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-1500:]
    assert set(GIT_REPO_VARIABLES) <= set(test_env.RUNNER)


def test_git_config_isolation(tmp_path: Path) -> None:
    """#5110: with git's local env vars (including GIT_DIR and GIT_CONFIG) pointing at a throwaway repository, an
    affected test passes and leaves that repository's `.git/config` byte-identical."""
    listed = subprocess.run(
        ["git", "rev-parse", "--local-env-vars"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    assert set(listed) <= set(test_env.GIT_REPO)
    outer = tmp_path / "outer"
    subprocess.run(["git", "init", "-q", str(outer)], check=True)
    config = outer / ".git" / "config"
    before = config.read_bytes()
    env = {
        **os.environ,
        "GIT_DIR": str(outer / ".git"),
        "GIT_COMMON_DIR": str(outer / ".git"),
        "GIT_INDEX_FILE": str(outer / ".git" / "index"),
        "GIT_WORK_TREE": str(outer),
        "GIT_CONFIG": str(config),
    }
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-n",
            "0",
            "gatekeeper/tests/test_approvals_record_idempotent.py::test_a_record_pushed_again_with_a_later_time_is_success",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-1500:]
    assert config.read_bytes() == before


# slow: a nested pytest of the selector's two whole test files (72 tests, serial), so its time is theirs: 31-38 s alone
# (#4087), 12 s since test_affected_tests.py parses each source once (#4202), over 60 s on a loaded nightly before
@pytest.mark.slow
def test_the_selector_tests_pass_in_the_queues_environment() -> None:
    """#2449: the same two files, run with the queue's variables set, as the queue's CI runs them."""
    env = {**os.environ, "GITHUB_HEAD_REF": "mergify/merge-queue/abc", "GATE_IN_QUEUE": "1"}
    env["GITHUB_EVENT_NAME"], env["GITHUB_ACTIONS"] = "pull_request", "true"
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-n",
            "0",
            "-p",
            "no:cacheprovider",
            "tests/test_affected_tests.py",
            "tests/test_affected_tests_floor.py",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-500:]
