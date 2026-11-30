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
    # uv.lock is no build input under these rules, and no test under the one root names it: that root's tests run
    # (F1's fallback), and the sweep
    assert done.returncode == 0, done.stderr
    assert "a build input" not in done.stderr
    assert done.stdout.split() == ["lib/tests/test_l.py", "tests/test_a.py"]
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
        exclude=[],
        python_files=["test_*.py", "*_test.py"],
        norecurse=[
            "*.egg",
            ".*",
            "_darcs",
            "build",
            "CVS",
            "dist",
            "node_modules",
            "venv",
            "{arch}",
        ],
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
        # no testpaths, or none that matches a file: pytest collects from the directory it runs in
        ({"pyproject.toml": "[project]\nname = 'x'\n"}, ["."]),
        ({"pytest.ini": "[pytest]\ntestpaths = missing\n"}, ["."]),
        ({}, ["."]),
        (
            {"pytest.ini": '[pytest]\ntestpaths = "my tests" checks\n'},
            ["my tests", "checks"],
        ),  # shlex, as pytest
        (
            {"pytest.ini": "[pytest]\ntestpaths = **/unit\n"},
            ["functional/unit", "unit"],
        ),  # recursive glob
        # pytest.ini is the source even with no [pytest] section: pyproject.toml's testpaths are not read
        ({"pytest.ini": "", "pyproject.toml": '[tool.pytest]\ntestpaths = ["native"]\n'}, ["."]),
    ],
)
def test_the_default_roots_are_pytests_testpaths_else_the_repo_root(
    tmp_path, monkeypatch, files, roots
) -> None:
    monkeypatch.chdir(tmp_path)
    # the directories the entries name: pytest keeps a testpaths entry that exists
    for root in ("unit", "functional/unit", "checks", "t", "native", "my tests"):
        (tmp_path / root).mkdir(parents=True)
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
        "/*.md",  # the former top-level `.md` rule of the selector's code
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
    assert found.exclude == ["*/e2e/*"]  # the former `"/e2e/" not in` filter of every test file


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
    # prose no row, sweep or test reads: the fallback, the test roots' tests (F3 of pass 1)
    assert a.targets(["other/intro.md"]) == ["tests/test_copy.py"]


def test_a_python_without_tomllib_selects_the_whole_suite_for_a_lockfile(
    consumer, monkeypatch
) -> None:
    """Before Python 3.11 the floor can't read `uv.lock`, so it can't tell which tests import a moved package; nor
    pyproject.toml's `testpaths`, so pytest's root is the directory it runs in, `.`."""
    change(consumer, "uv.lock", "version = 1\n# moved\n")
    monkeypatch.setattr(a, "tomllib", None)
    assert a.targets(["uv.lock"], "main", build_inputs="floor") == ["."]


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


def probe(root: Path, files: dict[str, str], change: str) -> list[str]:
    """The packaged script's targets in a scratch repo holding `files`, after one commit that changes `change` (the
    verifier's repro on #3202, pass 1)."""
    write(root, files)
    git("init", "-q", cwd=root)
    git("add", ".", cwd=root)
    git("commit", "-qm", "base", cwd=root)
    (root / change).write_text((root / change).read_text() + "\n# changed\n")
    git("commit", "-qam", "change", cwd=root)
    clean = {k: v for k, v in os.environ.items() if k not in QUEUE_VARS}
    done = subprocess.run(
        [sys.executable, str(SKILL / "scripts/affected_tests.py"), "HEAD~1"],
        cwd=root,
        env=clean,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.split()


def test_f1_a_source_change_nothing_names_runs_the_configured_roots(tmp_path) -> None:
    """F1: a test reaches `app/_internal.py` only through a facade, under a root that is not `tests`: with no narrower
    scope the change runs the test roots' files, never nothing."""
    files = {
        "pytest.ini": "[pytest]\ntestpaths = checks\n",
        "app/_internal.py": "value = 1\n",
        "app/facade.py": "from app._internal import value\n",
        "checks/test_behavior.py": "from app.facade import value\n\n\ndef test_value(): assert value == 1\n",
    }
    assert probe(tmp_path, files, "app/_internal.py") == ["checks/test_behavior.py"]


def test_f2_a_consumers_e2e_conftest_selects_its_directory(tmp_path) -> None:
    """F2: `/e2e/` is no exclusion of the pack's: a consumer's tests/e2e/conftest.py selects the tests under it."""
    files = {
        "pytest.ini": "[pytest]\ntestpaths = tests\n",
        "tests/e2e/conftest.py": "",
        "tests/e2e/test_behavior.py": "def test_value(): assert True\n",
    }
    assert probe(tmp_path, files, "tests/e2e/conftest.py") == ["tests/e2e/test_behavior.py"]


def test_f2_select_exclude_tests_leaves_out_the_test_files_it_matches(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(a, "MAP", tmp_path / ".no-map")
    write(
        tmp_path,
        {
            "docs/agents/gatekeeper.md": policy("  exclude_tests: ['*/e2e/*']\n"),
            "tests/e2e/conftest.py": "",
            "tests/e2e/test_live.py": "def test_live(): pass\n",
            "tests/test_unit.py": "def test_unit(): pass\n",
        },
    )
    assert a.targets(["tests/e2e/conftest.py"]) == []
    assert a.targets(["tests/conftest.py"]) == ["tests/test_unit.py"]


@pytest.mark.parametrize("prose", ["README.md", "guide/README.md"])
def test_f3_product_prose_with_no_rule_for_it_runs_the_test_roots(tmp_path, prose) -> None:
    """F3: a top-level `.md` is no default non-product path, and prose no sweep or doc_tests row covers still runs the
    roots' tests rather than nothing."""
    files = {
        "pytest.ini": "[pytest]\ntestpaths = tests\n",
        "tests/test_behavior.py": "def test_value(): assert True\n",
        prose: "Some prose\n",
    }
    assert probe(tmp_path, files, prose) == ["tests/test_behavior.py"]


@pytest.mark.parametrize("prose", ["docs/README.md", "lib/CHANGELOG.md"])
def test_f3_the_default_non_product_paths_still_select_nothing(tmp_path, prose) -> None:
    files = {
        "pytest.ini": "[pytest]\ntestpaths = tests\n",
        "tests/test_behavior.py": "def test_value(): assert True\n",
        prose: "Some prose\n",
    }
    assert probe(tmp_path, files, prose) == []


def test_f3_a_root_anchored_non_product_glob_matches_the_top_level_only(
    tmp_path, monkeypatch
) -> None:
    """`/*.md` in `select.non_product` names a `.md` at the repo's root, its `*` crossing no `/`: this repo's rule."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(a, "MAP", tmp_path / ".no-map")
    write(
        tmp_path,
        {
            "docs/agents/gatekeeper.md": policy("  non_product: ['/*.md']\n"),
            "tests/test_unit.py": "def test_unit(): pass\n",
        },
    )
    assert a.targets(["README.md"]) == []
    assert a.targets(["guide/README.md"]) == ["tests/test_unit.py"]
    assert a.targets(["notes.md/inner.md"]) == [
        "tests/test_unit.py"
    ]  # one part per `/`: no match below the root


@pytest.mark.parametrize(
    ("spelling", "test"),
    [
        (".", "test_root.py"),
        ("./tests", "tests/test_root.py"),
        ("tests/", "tests/test_root.py"),
        ("tests", "tests/test_root.py"),
    ],
)
def test_f4_a_changed_test_selects_itself_under_any_testpaths_spelling(
    tmp_path, spelling, test
) -> None:
    files = {
        "pytest.ini": f"[pytest]\ntestpaths = {spelling}\n",
        test: "def test_value(): assert True\n",
    }
    assert probe(tmp_path, files, test) == [test]


def test_f4_testpaths_are_normalized(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    write(tmp_path, {"pytest.ini": "[pytest]\ntestpaths = ./tests checks/ tests . missing\n"})
    (tmp_path / "tests").mkdir()
    (tmp_path / "checks").mkdir()
    assert a.rules().roots == [
        "tests",
        "checks",
        ".",
    ]  # once each; an entry that matches nothing dropped


def test_f4_a_repo_root_suite_skips_what_pytest_does_not_collect(tmp_path, monkeypatch) -> None:
    """A `.` root walks the repo as pytest does: no hidden directory, virtualenv or build output."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(a, "MAP", tmp_path / ".no-map")
    write(
        tmp_path,
        {
            "pytest.ini": "[pytest]\ntestpaths = .\n",
            "test_top.py": "def test_top(): pass\n",
            "pkg/test_pkg.py": "def test_pkg(): pass\n",
            ".venv/lib/test_vendored.py": "def test_v(): pass\n",
            "venv/test_v2.py": "def test_v(): pass\n",
            "build/test_built.py": "def test_b(): pass\n",
            "node_modules/x/test_n.py": "def test_n(): pass\n",
        },
    )
    assert a.targets(["conftest_helper.txt"]) == ["pkg/test_pkg.py", "test_top.py"]


def test_toml_is_read_through_tomli_where_the_standard_library_has_no_tomllib(tmp_path) -> None:
    """Before Python 3.11 the project's `tomli`, where installed, reads pyproject.toml's `testpaths`."""
    (tmp_path / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["checks"]\n')
    (tmp_path / "checks").mkdir()
    code = (
        "import sys, tomllib\n"
        "sys.modules['tomli'], sys.modules['tomllib'] = tomllib, None\n"
        "import importlib.util\n"
        f"spec = importlib.util.spec_from_file_location('loaded', {str(SKILL / 'scripts/affected_tests.py')!r})\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "print(module.rules().roots)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert (done.returncode, done.stdout.strip()) == (0, "['checks']"), done.stderr


def test_f4_under_a_repo_root_suite_a_changed_test_selects_only_itself(tmp_path) -> None:
    files = {
        "pytest.ini": "[pytest]\ntestpaths = .\n",
        "test_root.py": "def test_value(): assert True\n",
        "test_other.py": "def test_other(): assert True\n",
    }
    assert probe(tmp_path, files, "test_root.py") == ["test_root.py"]


# Consumers whose pytest config the selector must read as pytest does (#3201, verifier pass 2): each a pytest.ini
# (`{root}` the scratch repo's absolute path), its files, and a nested conftest whose directory the selector selects.
COLLECTION = {
    "plain tests": ("testpaths = tests", {"tests/unit/test_a.py", "tests/test_b.py"}, "tests/unit"),
    "./tests": ("testpaths = ./tests", {"tests/unit/test_a.py", "tests/test_b.py"}, "tests/unit"),
    "tests/": ("testpaths = tests/", {"tests/unit/test_a.py", "tests/test_b.py"}, "tests/unit"),
    "repo root": (
        "testpaths = .",
        {
            "test_top.py",
            "pkg/test_p.py",
            ".hidden/test_h.py",
            "build/test_x.py",
            "env/test_v.py",
            "__pycache__/test_c.py",
            "conda/test_k.py",
        },
        "pkg",
    ),
    "file root": (
        "testpaths = tests/test_one.py",
        {"tests/test_one.py", "tests/test_two.py"},
        "tests",
    ),
    "**/tests glob": (
        "testpaths = **/tests",
        {"a/tests/test_a.py", "a/b/tests/test_b.py", "c/test_c.py"},
        "a/b/tests",
    ),
    "python_files with a /": (
        "testpaths = tests\npython_files = unit/check_*.py",
        {"tests/unit/check_a.py", "tests/check_b.py", "tests/unit/test_c.py"},
        "tests/unit",
    ),
    "no testpaths": ("", {"test_top.py", "pkg/test_p.py", "node_modules/test_n.py"}, "pkg"),
    "*/tests glob": (
        "testpaths = */tests",
        {"pkg/tests/unit/test_a.py", "other/tests/test_b.py", "loose/test_c.py"},
        "pkg/tests/unit",
    ),
    "absolute root": (
        "testpaths = {root}/tests",
        {"tests/unit/test_a.py", "tests/test_b.py"},
        "tests/unit",
    ),
    "norecursedirs override": (
        "testpaths = tests\nnorecursedirs = .git",
        {"tests/build/test_a.py", "tests/test_b.py"},
        "tests/build",
    ),
    "*_test.py": (
        "testpaths = tests",
        {"tests/unit/a_test.py", "tests/unit/b_test.py", "tests/test_b.py"},
        "tests/unit",
    ),
    "custom python_files": (
        "testpaths = tests\npython_files = check_*.py",
        {"tests/unit/check_a.py", "tests/unit/test_ignored.py", "tests/check_b.py"},
        "tests/unit",
    ),
}


def collected(root: Path, *args: str) -> set[str]:
    """The test files `pytest --collect-only -q` reports in `root`, relative to it."""
    clean = {k: v for k, v in os.environ.items() if k not in (*QUEUE_VARS, "PYTEST_ADDOPTS")}
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *args],
        cwd=root,
        env=clean,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode in (0, 5), done.stdout + done.stderr
    return {line.split("::")[0] for line in done.stdout.splitlines() if "::" in line}


@pytest.mark.parametrize("case", list(COLLECTION))
def test_the_selector_collects_the_test_files_pytest_collects(tmp_path, monkeypatch, case) -> None:
    """A differential check against pytest itself: the selector's test files are the files pytest collects, for a
    root build input its roots collect what pytest collects, and a nested conftest selects exactly the files pytest
    collects under its directory."""
    config, tests, nested = COLLECTION[case]
    files = {name: "def test_x(): assert True\n" for name in tests}
    files.update({"pytest.ini": f"[pytest]\n{config.replace('{root}', str(tmp_path))}\n"})
    files.update({"conftest.py": "", f"{nested}/conftest.py": "", "env/pyvenv.cfg": "home = /x\n"})
    files.update({"conda/conda-meta/history": ""})
    everything = collected(tmp_path_with(tmp_path, files))
    assert everything, "the fixture collects something"
    monkeypatch.chdir(tmp_path)
    assert {path.as_posix() for path in a.test_files(a.rules())} == everything
    whole = probe_again(tmp_path, "conftest.py")
    assert collected(tmp_path, *whole) == everything
    under_nested = {f for f in everything if f.startswith(f"{nested}/")}
    assert set(probe_again(tmp_path, f"{nested}/conftest.py")) == under_nested
    # a changed test pytest collects selects itself, and only itself (pass 2's glob-root case)
    for test in sorted(under_nested)[:1]:
        assert probe_again(tmp_path, test) == [test]


def tmp_path_with(root: Path, files: dict[str, str]) -> Path:
    write(root, files)
    git("init", "-q", cwd=root)
    git("add", ".", cwd=root)
    git("commit", "-qm", "base", cwd=root)
    return root


def probe_again(root: Path, change: str) -> list[str]:
    """The packaged script's targets after one more commit changing `change` (against the commit before it)."""
    (root / change).write_text((root / change).read_text() + "# changed\n")
    git("commit", "-qam", f"change {change}", cwd=root)
    clean = {k: v for k, v in os.environ.items() if k not in QUEUE_VARS}
    done = subprocess.run(
        [sys.executable, str(SKILL / "scripts/affected_tests.py"), "HEAD~1"],
        cwd=root,
        env=clean,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.split()


def test_f7_policy_md_says_what_exclude_tests_leaves_unfiltered() -> None:
    """F7 of pass 2: `exclude_tests` narrows only the files the selector enumerates; a whole-suite selection, the
    sweeps, `doc_tests` and the map's node ids are not filtered, and the docs say so."""
    row = next(
        line
        for line in (SKILL / "policy.md").read_text().splitlines()
        if line.startswith("| `select` | `test_roots`")
    )
    assert "`exclude_tests`" in row
    for unfiltered in ("whole-suite selection", "sweeps", "`doc_tests`", "node ids"):
        assert unfiltered in row.split("`exclude_tests` are")[1].split(". ")[0], unfiltered


def test_f7_a_whole_suite_selection_is_not_filtered_by_exclude_tests(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    write(
        tmp_path,
        {
            "docs/agents/gatekeeper.md": policy("  exclude_tests: ['*/e2e/*']\n"),
            "pytest.ini": "[pytest]\ntestpaths = tests\n",
            "tests/e2e/test_live.py": "def test_live(): pass\n",
        },
    )
    assert a.targets(["uv.lock"], build_inputs="full") == ["tests"]


def test_a_testpaths_entry_outside_the_repo_is_no_root(tmp_path, monkeypatch) -> None:
    """An absolute `testpaths` entry outside the project names no path git reports: it is dropped, and with nothing
    left the root is pytest's, the project's root."""
    (tmp_path / "outside").mkdir()
    (tmp_path / "repo" / "tests").mkdir(parents=True)
    monkeypatch.chdir(tmp_path / "repo")
    write(
        tmp_path / "repo",
        {"pytest.ini": f"[pytest]\ntestpaths = {tmp_path / 'outside'} ../outside\n"},
    )
    assert a.rules().roots == ["."]
