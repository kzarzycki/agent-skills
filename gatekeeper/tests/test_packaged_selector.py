"""The packaged test selector (scripts/affected_tests.py and scripts/cross_change_tests.py, #3201): it runs in a repo
that installs only the gatekeeper's skill folder, reads its rules from that repo's gatekeeper.md `select` block, and
gives a repo with no `select` rules the defaults policy.md names."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "gatekeeper" / "skills" / "gatekeeper"
sys.path.insert(0, str(SKILL / "scripts"))
import affected_tests as a

# the runner's variables that put the selector in the queue: a run here is a PR head's, as the root conftest leaves it
QUEUE_VARS = ("GITHUB_HEAD_REF", "GATE_IN_QUEUE")


def git(*args: str, cwd: Path | None = None) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)


def policy(select: str) -> str:
    return f"# Gatekeeper\n\n## Policy\n\n```yaml\nselect:\n{select}```\n"


SUITE = {
    "pyproject.toml": '[tool.pytest.ini_options]\ntestpaths = ["tests", "lib/tests"]\n',
    "uv.lock": "version = 1\n",
    "conftest.py": "",
    "tests/test_a.py": "def test_a(): pass\n",
    "tests/unit/conftest.py": "",
    "tests/unit/test_u.py": "def test_u(): pass\n",
    "tests/unit/deep/test_d.py": "def test_d(): pass\n",
    "lib/tests/test_l.py": "def test_l(): pass\n",
    "lib/app.py": "x = 1\n",
}


@pytest.fixture
def consumer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repo that holds the gatekeeper's skill folder only where an install puts it (`.claude/skills/gatekeeper`), no
    `tools/` and no selector of its own, with a pytest suite under the two `testpaths` and a branch `work` off `main`."""
    shutil.copytree(
        SKILL, tmp_path / ".claude/skills/gatekeeper", ignore=shutil.ignore_patterns("__pycache__")
    )
    write(tmp_path, SUITE)
    git("init", "-q", "-b", "main", cwd=tmp_path)
    git("add", "-A", cwd=tmp_path)
    git("commit", "-qm", "base", cwd=tmp_path)
    git("checkout", "-qb", "work", cwd=tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(a, "MAP", tmp_path / ".no-map")
    return tmp_path


def select_in(
    repo: Path, *extra: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """The installed copy's run in `repo` against `main`, as a consumer's `Affected tests:` command runs it."""
    clean = {k: v for k, v in os.environ.items() if k not in QUEUE_VARS}
    script = (
        repo / ".claude/skills/gatekeeper/scripts" / (extra[0] if extra else "affected_tests.py")
    )
    return subprocess.run(
        [sys.executable, str(script), *extra[1:], "main"],
        cwd=repo,
        env={**clean, **(env or {})},
        capture_output=True,
        text=True,
        check=False,
    )


def change(repo: Path, name: str, text: str) -> None:
    (repo / name).write_text(text)
    git("commit", "-qam", f"change {name}", cwd=repo)


def test_an_installed_copy_selects_a_nested_conftests_directory(consumer: Path) -> None:
    change(consumer, "tests/unit/conftest.py", "# setup\n")
    done = select_in(consumer)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["tests/unit/deep/test_d.py", "tests/unit/test_u.py"]
    assert "tests/unit/conftest.py: test setup: the 2 test files under tests/unit" in done.stderr


def test_an_installed_copy_selects_the_whole_suite_for_a_lockfile_outside_the_queue(
    consumer: Path,
) -> None:
    change(consumer, "uv.lock", "version = 1\n# moved\n")
    done = select_in(consumer)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["tests", "lib/tests"]  # pytest's testpaths: the default roots
    assert "uv.lock: a build input, which every test reads: the whole suite" in done.stderr


def test_an_installed_cross_change_run_on_a_pr_head_selects_as_the_selector_does(
    consumer: Path,
) -> None:
    """The batch command's PR-head run (`--pr-head`), with no per-test map: the head is no merge of PRs, so it runs the
    branch's affected tests."""
    change(consumer, "tests/unit/conftest.py", "# setup\n")
    done = select_in(consumer, "cross_change_tests.py", "--pr-head")
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["tests/unit/deep/test_d.py", "tests/unit/test_u.py"]


def test_an_installed_copy_reads_its_rules_from_the_repos_gatekeeper_md(consumer: Path) -> None:
    write(
        consumer,
        {
            "docs/agents/gatekeeper.md": policy(
                "  test_roots: [lib/tests]\n  build_inputs: [lib/*.py]\n"
                "  sweeps: [tests/test_*.py]\n"
            )
        },
    )
    git("add", "-A", cwd=consumer)
    git("commit", "-qm", "policy", cwd=consumer)
    change(consumer, "uv.lock", "version = 1\n# moved\n")
    done = select_in(consumer)
    # uv.lock is no build input under these rules, and no test under the one root names it: the sweep alone runs
    assert done.returncode == 0, done.stderr
    assert "a build input" not in done.stderr
    assert done.stdout.split() == ["tests/test_a.py"]
    change(consumer, "lib/app.py", "x = 2\n")
    assert select_in(consumer).stdout.split() == [
        "lib/tests"
    ]  # a declared build input glob: the declared root


def test_a_repo_with_no_select_rules_gets_the_defaults(consumer: Path) -> None:
    """No gatekeeper.md, then one with a policy but no `select`: the same defaults either way."""
    expected = a.Rules(
        roots=["tests", "lib/tests"],
        build_inputs=["pyproject.toml", "uv.lock", "conftest.py"],
        non_product=["docs/*", "*CHANGELOG.md", ".agents/*", ".claude/*"],
        sweeps=[],
        doc_tests=[],
        in_queue="floor",
    )
    assert a.rules() == expected
    write(
        consumer,
        {
            "docs/agents/gatekeeper.md": "# Gatekeeper\n\n## Policy\n\n```yaml\nloop:\n  gate: make\n```\n"
        },
    )
    assert a.rules() == expected
    # and the selection follows them: a root conftest is a build input, a changelog is non-product, no sweep is added
    assert a.targets(["conftest.py"], build_inputs="full") == ["tests", "lib/tests"]
    assert a.targets(["lib/CHANGELOG.md"]) == []
    assert a.targets(["tests/test_a.py"]) == ["tests/test_a.py"]


@pytest.mark.parametrize(
    ("files", "roots"),
    [
        ({"pytest.ini": "[pytest]\ntestpaths = unit\n    functional\n"}, ["unit", "functional"]),
        ({"tox.ini": "[pytest]\ntestpaths = checks\n"}, ["checks"]),
        ({"setup.cfg": "[tool:pytest]\ntestpaths = t\n"}, ["t"]),
        ({"pyproject.toml": '[tool.pytest]\ntestpaths = ["native"]\n'}, ["native"]),
        ({"pyproject.toml": "[project]\nname = 'x'\n"}, ["tests"]),
        ({}, ["tests"]),
    ],
)
def test_the_default_roots_are_pytests_testpaths_else_tests(
    tmp_path, monkeypatch, files, roots
) -> None:
    monkeypatch.chdir(tmp_path)
    write(tmp_path, files)
    assert a.rules().roots == roots


def test_a_mistyped_rule_is_refused_not_read_as_none(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    write(tmp_path, {"docs/agents/gatekeeper.md": policy("  sweeps: tests/test_x.py\n")})
    with pytest.raises(SystemExit, match="sweeps"):
        a.rules()


def test_this_repos_rules_are_the_selectors_former_constants(monkeypatch) -> None:
    """The values moved from the selector's code to gatekeeper.md unchanged (#3201), but the selector's own path; the
    old engineering-loop folder's glob writes its `/` as `[/]`, which matches the same paths."""
    monkeypatch.chdir(ROOT)
    found = a.rules()
    assert found.roots == [
        "tests",
        "engineering/tests",
        "gatekeeper/tests",
        "loop/tests",
        "github/tests",
        "chief-of-staff/tests",
        "omnigent/tests",
    ]
    assert found.build_inputs == [
        "pyproject.toml",
        "uv.lock",
        "mise.toml",
        "conftest.py",
        "gatekeeper/skills/gatekeeper/scripts/affected_tests.py",
        "gatekeeper/skills/gatekeeper/scripts/gatekeeper.py",
    ]
    assert set(found.non_product) == {
        "docs/*",
        "*/changelog.d/*",
        "*CHANGELOG.md",
        ".agents/*",
        ".claude/*",
        "apm.yml",
        "apm.lock.yaml",
    }
    assert found.sweeps == ["tests/test_skill_*.py", "tests/test_one_package_per_skill_name.py"]
    assert found.doc_tests == [
        {
            "paths": ["loop/skills/engineering-loop/*", "engineering/skills/engineering-loop[/]*"],
            "tests": ["tests/test_old_paths.py"],
        }
    ]
    assert found.in_queue == "floor"


def test_a_doc_tests_row_runs_its_tests_for_prose_it_matches(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    write(
        tmp_path,
        {
            "tests/test_copy.py": "def test_c(): pass\n",
            "docs/agents/gatekeeper.md": policy(
                "  doc_tests:\n    - paths: [guide/*]\n      tests: [tests/test_copy.py]\n"
            ),
        },
    )
    monkeypatch.setattr(a, "MAP", tmp_path / ".no-map")
    assert a.targets(["guide/intro.md"]) == ["tests/test_copy.py"]
    assert a.targets(["other/intro.md"]) == []


def test_a_python_without_tomllib_selects_the_whole_suite_for_a_lockfile(
    consumer, monkeypatch
) -> None:
    """Before Python 3.11 the floor can't read `uv.lock`, so it can't tell which tests import a moved package; nor
    pyproject.toml's `testpaths`, so the root is `tests`."""
    change(consumer, "uv.lock", "version = 1\n# moved\n")
    monkeypatch.setattr(a, "tomllib", None)
    assert a.targets(["uv.lock"], "main", build_inputs="floor") == ["tests"]


def test_a_python_without_packages_distributions_knows_no_import_name(monkeypatch) -> None:
    """Before Python 3.10 there is no map of modules to distributions: no name is known, so the floor runs the suite."""
    monkeypatch.delattr(a.importlib.metadata, "packages_distributions")
    assert a.import_names("pyyaml") == set()


@pytest.mark.parametrize("name", ["affected_tests.py", "cross_change_tests.py"])
def test_a_script_loaded_by_path_finds_its_siblings(tmp_path, name) -> None:
    """A caller that loads the script by its path, with its folder on no import path, still reaches the gatekeeper
    and the selector beside it."""
    (tmp_path / "docs/agents").mkdir(parents=True)
    (tmp_path / "docs/agents/gatekeeper.md").write_text(policy("  test_roots: [checks]\n"))
    code = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('loaded', {str(SKILL / 'scripts' / name)!r})\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "rules = (module.a if hasattr(module, 'a') else module).rules\n"
        "print(rules().roots)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert (done.returncode, done.stdout.strip()) == (0, "['checks']"), done.stderr


def test_a_changed_test_file_under_any_test_root_runs(consumer) -> None:
    """A test file under a root other than `tests`, which names nothing the name match finds, still runs itself."""
    write(consumer, {"lib/tests/test_quiet.py": "def test_q(): pass\n"})
    assert a.targets(["lib/tests/test_quiet.py"]) == ["lib/tests/test_quiet.py"]
