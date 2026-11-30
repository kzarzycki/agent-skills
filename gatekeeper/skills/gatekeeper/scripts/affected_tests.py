"""The tests a change touches, as one pytest target per line: a project's `Affected tests:` command and its merge
queue's batch command (cross_change_tests.py beside it) run it from the project's root, in the project's environment,
where its tests' imports resolve: `uv run --with PyYAML python <this folder>/affected_tests.py [<base>]`.

When it can't tell exactly, it runs the narrowest set it can still name, never nothing for a product change (#2217).
The changed files come from `git diff` against the base (origin/main, or the argument); a base git can't resolve
(the all-zeros SHA of a new branch) falls back to the merge base with origin's default branch, and with no merge base
either the run fails. The project's rules are its docs/agents/gatekeeper.md `select:` block, the checkout's copy
(policy.md, `select`): `test_roots` (else pytest's own `testpaths`, `python_files` and `norecursedirs`, as pytest reads them), `build_inputs` (else pyproject.toml, uv.lock and the
root conftest.py), `non_product` (beside docs/*, *CHANGELOG.md, .agents/* and .claude/*; one starting with `/` matches from the root,
its `*` crossing no `/`), `sweeps` and `doc_tests` (else none). A build input, which every test reads, runs the whole suite. A nested conftest.py runs the
test files under its directory (#1460). A changed test file runs. A changed file a test reads by path runs the tests
whose source names its path, or its parent directory and file name, quoted (#2216). A changed script runs the tests
that executed the lines it changed, read from the test map the nightly builds (below), else every test file that names
its stem (another non-markdown file: its file name); a file no test names runs its package's tests, else those of its
nearest directory that has some, else every test under the roots. Other prose (a `.md` outside `non_product`) runs
its `doc_tests`, and with no `doc_tests` row, sweep or reader the same fallback. Every product change runs the
`sweeps`. Zero tests run only when every changed path is non-product and no test reads it, and the
run says `0 selected: non-product`. In the merge queue (`GITHUB_HEAD_REF` under `mergify/merge-queue/`, or
`GATE_IN_QUEUE=1`) a build input selects the whole suite only under `select.build_inputs_in_queue: full`; under
`floor`, the default, it selects the other changed files' tests, and for a changed `uv.lock` the tests that import a
package whose version changed (#2445). A selection of over half the test files runs as picked (#1872): only the
nightly runs the whole suite.

The test map is `.test-map/` (env `TEST_MAP`): `coverage`, the nightly's coverage data with one context per test
(`pytest --cov-context=test`), and `sha`, its commit. A changed line of a script is looked up at its old position, and
the tests that executed it run, one node id each (its file when the id holds a space or names a test the file no
longer has). The name match decides for a script the map does not hold or that changed on main since it, a map whose
commit is missing or data unreadable, and a changed line an import or subprocess ran. A line beside an inserted whole
new undecorated function or class is not changed; beside any other insertion it is. Beside the map's tests it adds
every test file that names the script and changed on main since the map, and of those the tests the nightly skipped
(the map's `skipped` list, else every such file that can skip). A line no test ran selects nothing.
"""

from __future__ import annotations

import argparse
import configparser
import fnmatch
import glob
import importlib.metadata
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, NamedTuple

try:
    import tomllib
# Python before 3.11: the project's tomli, else no lockfile floor and no TOML test roots
except ImportError:
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ImportError:
        tomllib = None  # type: ignore[assignment]

HERE = Path(__file__).resolve().parent
# the project's rules: the `select:` block of its policy, the checkout's copy (rules)
POLICY = Path("docs/agents/gatekeeper.md")
# what a repo with no `select.build_inputs` has: the runner's config, the lock, the root conftest
DEFAULT_BUILD_INPUTS = ("pyproject.toml", "uv.lock", "conftest.py")
# paths no product test can fail on, unless a test reads one by path, whatever `select.non_product` adds: design notes,
# changelogs, an agent's config and vendored skills (fnmatch: `*` crosses `/`)
DEFAULT_NON_PRODUCT = ("docs/*", "*CHANGELOG.md", ".agents/*", ".claude/*")
MAP = Path(os.environ.get("TEST_MAP", ".test-map"))
SKIPS = re.compile(r"needs_tool|skipif|pytest\.skip|importorskip")


class Rules(NamedTuple):
    """The project's selection rules (rules): its test roots, build inputs, non-product globs, the sweeps every
    product change runs, the tests each prose glob runs (`doc_tests` rows of `paths` and `tests`), what a build
    input selects in the queue, the globs of test files left out of the ones it enumerates (`exclude_tests`; a whole
    suite, the sweeps, doc_tests and the map's node ids are not filtered), and pytest's `python_files` and
    `norecursedirs`."""

    roots: list[str]
    build_inputs: list[str]
    non_product: list[str]
    sweeps: list[str]
    doc_tests: list[dict[str, Any]]
    in_queue: str
    exclude: list[str]
    python_files: list[str]
    norecurse: list[str]


def select_block() -> dict[str, Any]:
    """gatekeeper.md's `select` section, read and checked by the gatekeeper beside this script (its settings()), so
    a mistyped rule is refused rather than read as none; {} without the file."""
    if not POLICY.is_file():
        return {}
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import approvals

    try:
        return approvals.settings(approvals.Policy(POLICY.read_text())).get("select") or {}
    except approvals.Refused as exc:
        raise SystemExit(f"affected-tests: {exc}") from None


def ini_args(value: Any) -> list[str]:
    """An `args` value as pytest reads it (Config._getini): an ini string split by shlex, a TOML list as it is."""
    return shlex.split(value) if isinstance(value, str) else [str(item) for item in value or []]


def ini_section(name: str, section: str) -> dict[str, Any] | None:
    found = configparser.ConfigParser(interpolation=None)
    if not (Path(name).is_file() and found.read(name) and found.has_section(section)):
        return None
    return dict(found[section])


def pytest_config() -> dict[str, Any]:
    """The values of the config file pytest reads, found as pytest 9.1.1's findpaths does (locate_config,
    load_config_dict_from_file) in the project's root: pytest.toml or .pytest.toml (`[pytest]`), pytest.ini or
    .pytest.ini (`[pytest]`, always the source even when empty), pyproject.toml (`[tool.pytest]`, else
    `[tool.pytest.ini_options]`), tox.ini (`[pytest]`), setup.cfg (`[tool:pytest]`); {} with none, or with a TOML
    file and no TOML reader."""
    for name in ("pytest.toml", ".pytest.toml"):
        if Path(name).is_file():
            return (tomllib.loads(Path(name).read_text()).get("pytest") or {}) if tomllib else {}
    for name in ("pytest.ini", ".pytest.ini"):
        if Path(name).is_file():
            return ini_section(name, "pytest") or {}
    if Path("pyproject.toml").is_file() and tomllib:
        tool = tomllib.loads(Path("pyproject.toml").read_text()).get("tool", {}).get("pytest", {})
        native = {key: value for key, value in tool.items() if key != "ini_options"}
        if native or isinstance(tool.get("ini_options"), dict):
            return native or tool["ini_options"]
    for name, section in (("tox.ini", "pytest"), ("setup.cfg", "tool:pytest")):
        if (found := ini_section(name, section)) is not None:
            return found
    return {}


def repo_path(path: str) -> str | None:
    """`path` as git names it, relative to the project's root (`./tests` and `tests/` are `tests`, `.` the root);
    an absolute path inside the project made relative, None for one outside it."""
    given = Path(path)
    if given.is_absolute():
        try:
            given = given.resolve().relative_to(Path.cwd().resolve())
        except ValueError:
            return None
    normal = os.path.normpath(given.as_posix()).replace(os.sep, "/")
    return None if normal == ".." or normal.startswith("../") else normal


def expand(entries: list[str], literal: bool) -> list[str]:
    """Test roots as pytest expands `testpaths` (Config._decide_args: `sorted(glob.iglob(entry, recursive=True))`
    each), in git's path space; with `literal`, an entry with no wildcard is kept though it matches nothing."""
    roots: dict[str, None] = {}
    for entry in entries:
        found = sorted(glob.iglob(entry, recursive=True))
        if not found and literal and not glob.has_magic(entry):
            found = [entry]
        roots.update(dict.fromkeys(r for r in map(repo_path, found) if r is not None))
    return list(roots)


def under(path: str, root: str) -> bool:
    """Whether `path` (as git names it) is `root` or below it; everything is below the root `.`."""
    return root == "." or path == root or path.startswith(f"{root}/")


def rules() -> Rules:
    """The selection's rules: gatekeeper.md's `select` keys where set, else the defaults the module docstring names;
    the roots, file patterns and skipped directories pytest's own config gives where `select` sets no roots."""
    select, config = select_block(), pytest_config()
    roots = expand(select["test_roots"], literal=True) if select.get("test_roots") else []
    return Rules(
        # no roots: pytest's testpaths, and where they match nothing the directory it runs in (Config._decide_args)
        roots=roots or expand(ini_args(config.get("testpaths")), literal=False) or ["."],
        build_inputs=list(select.get("build_inputs", DEFAULT_BUILD_INPUTS)),
        non_product=list(dict.fromkeys([*DEFAULT_NON_PRODUCT, *select.get("non_product", [])])),
        sweeps=list(select.get("sweeps", [])),
        doc_tests=list(select.get("doc_tests", [])),
        in_queue=select.get("build_inputs_in_queue", "floor"),
        exclude=list(select.get("exclude_tests", [])),
        python_files=ini_args(config["python_files"])
        if "python_files" in config
        else list(PYTHON_FILES),
        norecurse=ini_args(config["norecursedirs"])
        if "norecursedirs" in config
        else list(NORECURSE),
    )


# pytest 9.1.1's defaults of the two ini values (python.py, main.py): the files it collects and, replaced by a
# configured `norecursedirs`, the directories it never walks into
PYTHON_FILES = ("test_*.py", "*_test.py")
NORECURSE = ("*.egg", ".*", "_darcs", "build", "CVS", "dist", "node_modules", "venv", "{arch}")


def fnmatch_ex(pattern: str, path: Path) -> bool:
    """pytest's _pytest.pathlib.fnmatch_ex on an absolute path: a pattern with no `/` matches the file name, any
    other the whole path, `*/`-prefixed when it is relative."""
    if "/" not in pattern:
        return fnmatch.fnmatch(path.name, pattern)
    return fnmatch.fnmatch(path.as_posix(), pattern if os.path.isabs(pattern) else f"*/{pattern}")


def pruned(folder: Path, norecurse: list[str]) -> bool:
    """Whether pytest's pytest_ignore_collect skips `folder`, a directory below a root: `__pycache__`, a virtualenv
    (`pyvenv.cfg` or `conda-meta/history`, _in_venv), or a `norecursedirs` match."""
    if folder.name == "__pycache__":
        return True
    if (folder / "pyvenv.cfg").is_file() or (folder / "conda-meta" / "history").is_file():
        return True
    return any(fnmatch_ex(pattern, folder.absolute()) for pattern in norecurse)


def collects(path: Path, r: Rules) -> bool:
    """Whether pytest collects the `.py` file `path` as a test module (pytest_collect_file: `python_files`)."""
    return path.suffix == ".py" and any(fnmatch_ex(p, path.absolute()) for p in r.python_files)


def test_files(r: Rules) -> list[Path]:
    """The test files under the roots as pytest collects them: a root that is a file as it is (an initial path);
    below a root directory every `python_files` match outside a directory pytest skips (pruned), each file once."""
    found: dict[Path, None] = {}
    for root in r.roots:
        base = Path(root)
        if base.is_file():
            found.setdefault(base)
            continue
        here: list[Path] = []
        for folder, dirs, names in os.walk(base):
            dirs[:] = [d for d in dirs if not pruned(Path(folder) / d, r.norecurse)]
            here += [Path(folder) / name for name in names if collects(Path(folder) / name, r)]
        found.update(dict.fromkeys(sorted(here)))
    return list(found)


def sweep_files(globs: list[str]) -> list[str]:
    """The test files the sweep globs name, from the project's root; a path with no wildcard as it is."""
    out: set[str] = set()
    for pattern in globs:
        out |= (
            {p.as_posix() for p in Path().glob(pattern)}
            if re.search(r"[*?[]", pattern)
            else {pattern}
        )
    return sorted(out)


def changed(base: str) -> list[str] | None:
    done = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", f"{base}...HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout.split() if done.returncode == 0 else None


def queue_build_inputs(using: Rules | None = None) -> str:
    """`floor` or `full`: what a build input selects here. Outside the merge queue it is `full`, as ever; inside it is
    gatekeeper.md's `select.build_inputs_in_queue`, `floor` when unset."""
    head = os.environ.get("GITHUB_HEAD_REF", "")
    if not (head.startswith("mergify/merge-queue/") or os.environ.get("GATE_IN_QUEUE") == "1"):
        return "full"
    return (using or rules()).in_queue


def locked(base: str | None, ref: str) -> dict[str, str] | None:
    """The package versions of `uv.lock` at `ref` (`HEAD` or the base), empty when there is none; None when this
    Python can't read TOML."""
    done = subprocess.run(
        ["git", "show", f"{ref}:uv.lock"], capture_output=True, text=True, check=False
    )
    if done.returncode:
        return {}
    if tomllib is None:
        return None
    try:
        data = tomllib.loads(done.stdout)
    except tomllib.TOMLDecodeError:
        return {}
    return {p["name"]: p.get("version", "") for p in data.get("package", []) if "name" in p}


def import_names(package: str) -> set[str]:
    """The names a package is imported by, from the top-level modules its installed distribution provides (`pyyaml` is
    imported as `yaml`), read from the distributions' files, not a `top_level.txt` a wheel may lack. Empty when no
    installed distribution provides one: the name is not known."""
    wanted = re.sub(r"[-_.]+", "-", package).lower()
    provided = getattr(importlib.metadata, "packages_distributions", None)  # Python 3.10+
    return {
        module
        for module, dists in (provided() if provided else {}).items()
        if any(re.sub(r"[-_.]+", "-", dist).lower() == wanted for dist in dists)
    }


def lock_floor(base: str | None, tests: list[Path], sources: dict[Path, str]) -> set[str] | None:
    """The test files that import a package `uv.lock` adds, removes or moves to another version since `base`; None
    when a moved package maps to no import name (not installed here), since the floor can't tell what imports it."""
    before, after = locked(base, base or "HEAD"), locked(base, "HEAD")
    if before is None or after is None:
        say("uv.lock: this Python reads no TOML (3.11+ does): the whole suite")
        return None
    said = sorted(
        name for name in before.keys() | after.keys() if before.get(name) != after.get(name)
    )
    picked: set[str] = set()
    for package in said:
        if not (names := import_names(package)):
            say(f"uv.lock: {package} maps to no import name: the whole suite")
            return None
        for name in names:
            use = re.compile(rf"^\s*(?:import|from)\s+{re.escape(name)}\b", re.MULTILINE)
            picked |= {str(t) for t in tests if use.search(sources[t])}
    say(f"uv.lock moved {len(said)} packages: {len(picked)} test files import them")
    return picked


def default_base() -> str | None:
    """The merge base of HEAD with origin's default branch (origin/HEAD, else origin/main), None when git has none."""
    head = subprocess.run(
        ["git", "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    branch = head.stdout.strip() if head.returncode == 0 and head.stdout.strip() else "origin/main"
    done = subprocess.run(
        ["git", "merge-base", branch, "HEAD"], capture_output=True, text=True, check=False
    )
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None


def resolve(base: str) -> tuple[str, list[str]] | None:
    """The base the selection diffs against and the files changed since it: `base`, else (a base git can't resolve,
    such as a new branch's all-zeros SHA) the merge base with origin's default branch; None when neither diffs."""
    if (files := changed(base)) is not None:
        return base, files
    if (fallback := default_base()) is None or (files := changed(fallback)) is None:
        return None
    say(
        f"the base {base} is no commit here: the merge base {fallback[:12]} with the default branch"
    )
    return fallback, files


QUOTE = "[\"'/]"


def reads(path: str, text: str) -> bool:
    """Whether a test's source names `path` as a file it reads: its whole path, or its parent directory and its file
    name each as a quoted string or a path segment (`GUIDE / "intro.md"` beside `"guide"`)."""
    if path in text:
        return True
    parent, name = Path(path).parent.name, Path(path).name
    if not parent:
        return False
    return all(re.search(f"{QUOTE}{re.escape(word)}{QUOTE}", text) for word in (name, parent))


def home_tests(path: str, tests: list[Path], roots: list[str]) -> tuple[str, list[str]]:
    """The tests of the package or directory nearest `path` that has any: walking up from its directory, the first of
    `<dir>/tests` (a test root) or `<dir>` itself (under a test root) that holds a test file, the repo root's
    suite last, and with none of those every test file under the test roots (`test_roots`, else pytest's `testpaths`,
    else the repo's root, as pytest collects). The fallback for a file no test names, since a change nothing names is not one nothing depends on."""
    parts = Path(path).parts[:-1]
    for depth in range(len(parts), -1, -1):
        here = "/".join(parts[:depth])
        for root in (f"{here}/tests" if here else "tests", here):
            inside = root and any(under(root, r) for r in roots)
            if inside and (found := [str(t) for t in tests if under(t.as_posix(), root)]):
                return root, found
    return "the test roots", [str(t) for t in tests]


HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? [^\n]*\n((?:[-+ \\][^\n]*\n?)*)", re.MULTILINE)
NEW_BLOCK = re.compile(r"(?:async\s+def|def|class)\s")


def new_block(added: list[str]) -> bool:
    """Whether inserted lines are only whole new undecorated `def`s or `class`es (blank lines between): code no import
    runs but its definition, so no existing test runs it until a changed caller does."""
    lines = [line for line in added if line.strip()]
    if not lines or not NEW_BLOCK.match(lines[0].lstrip()):
        return False
    indent = len(lines[0]) - len(lines[0].lstrip())
    for line in lines:
        depth = len(line) - len(line.lstrip())
        if depth < indent or (depth == indent and not NEW_BLOCK.match(line.lstrip())):
            return False  # a decorator, a constant, a statement at the block's own level
    return True


def old_lines(sha: str, path: str) -> tuple[set[int], set[int]]:
    """The lines of `path` at `sha` that the diff to HEAD changes, and the lines around each insertion of whole new
    undecorated functions or classes (new_block), which stand for that code without being changed themselves. Any
    other insertion counts the lines around it as changed: a decorator or a module-level line runs at import."""
    diff = subprocess.run(
        ["git", "diff", "-U0", "--no-renames", sha, "HEAD", "--", path],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    changed: set[int] = set()
    around: set[int] = set()
    for start, count, body in HUNK.findall(diff):
        first, n = int(start), int(count or 1)
        if n:
            changed.update(range(first, first + n))
        else:
            added = [line[1:] for line in body.splitlines() if line.startswith("+")]
            (around if new_block(added) else changed).update((first, first + 1))
    return changed, around - changed


def executed_by(path: str, sha: str, data) -> set[str] | None:
    """The test node ids that ran the lines of `path` changed since `sha`; None when the name match must decide."""
    ran = data.contexts_by_lineno(path) if path in data.measured_files() else None
    if ran is None:
        return None
    ids: set[str] = set()
    changed, around = old_lines(sha, path)
    for line in changed | around:
        # import or a subprocess ran a changed line: no test is named for that run. A line beside a new function or
        # class (old_lines) is not changed, so the import that ran it (the `def` line above, say) says nothing of
        # that code: only the tests that ran it count.
        if line in changed and "" in ran.get(line, ()):
            return None
        ids |= {c.split("|")[0] for c in ran.get(line, ()) if c}
    return ids


def load_map():
    """The map's commit and coverage data, or None when there is none or its commit is gone."""
    try:
        from coverage import CoverageData
        from coverage.exceptions import CoverageException
    except ImportError:
        return None
    try:
        sha = (MAP / "sha").read_text().strip()
        known = subprocess.run(
            ["git", "cat-file", "-e", f"{sha}^{{commit}}"], capture_output=True, check=False
        )
        data = CoverageData(basename=str(MAP / "coverage"))
        data.read()
        data.measured_files()  # opens the data now: a truncated file raises here, not mid-selection
        return (sha, data) if known.returncode == 0 else None
    except (OSError, CoverageException):
        return None


def skipped() -> set[str] | None:
    """The node ids the map's run skipped (`skipped` beside it, from tools/test_map_plugin.py), or None for a map with no
    such list, whose skips are then guessed from the test files' text (SKIPS)."""
    try:
        return set((MAP / "skipped").read_text().split())
    except OSError:
        return None


def moved_since(sha: str, base: str | None) -> set[str]:
    """The files that changed between the map's commit and the PR's base: the map has not seen them."""
    if base is None:
        return set()
    done = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", sha, base],
        capture_output=True,
        text=True,
        check=False,
    )
    return set(done.stdout.split())


def node_files(ids: set[str]) -> set[str]:
    """Node ids as pytest targets: the id itself when it has no whitespace and its test still exists; a parametrized id
    with whitespace (the gate splits on it) as its test function, every parameter of it; else its file."""
    out = set()
    for node in ids:
        file, _, name = node.partition("::")
        if not Path(file).exists():
            continue
        function = re.split(r"[\[]", name)[0]  # `test_x`, or `TestK::test_x` in a class
        alive = f"def {function.rsplit('::', 1)[-1]}(" in Path(file).read_text(errors="ignore")
        if alive and not re.search(r"\s", node):
            out.add(node)
        elif alive and not re.search(r"\s", function):
            out.add(f"{file}::{function}")
        else:
            out.add(file)
    return out


PACKAGE_CODE = re.compile(r"^([^/]+)/(?:[^/]+/)*(?:scripts|src)/[^/]+\.py$")


def package_tests(path: str, tests: list[Path], roots: list[str]) -> list[str]:
    """Every test file of the package whose `scripts/` or `src/` holds `path`, else none: the fallback when no test
    is found for a changed script, since a change nothing names or ran is not one nothing depends on (#2157)."""
    m = PACKAGE_CODE.match(path)
    if not m or f"{m[1]}/tests" not in roots:
        return []
    return [str(t) for t in tests if t.as_posix().startswith(f"{m[1]}/tests/")]


def say(line: str) -> None:
    """One line on stderr naming the rule that picked a target, so a slow run's log shows why it ran what it did."""
    print(f"affected-tests: {line}", file=sys.stderr)


def matches(path: str, glob: str) -> bool:
    """fnmatch, whose `*` crosses `/`; a glob starting with `/` is anchored at the root and matched part by part, so
    `/*.md` is a `.md` at the top level only."""
    if not glob.startswith("/"):
        return fnmatch.fnmatch(path, glob)
    parts, pattern = path.split("/"), glob[1:].split("/")
    return len(parts) == len(pattern) and all(map(fnmatch.fnmatch, parts, pattern))


def non_product(path: str, globs: list[str]) -> bool:
    """Whether `path` is one no product test can fail on (`globs`), unless a test reads it."""
    return any(matches(path, glob) for glob in globs)


def targets(
    files: list[str],
    base: str | None = None,
    build_inputs: str | None = None,
    using: Rules | None = None,
) -> list[str]:
    """The pytest targets for the change `files` since `base`: the narrowest set the rules above can name, under the
    project's rules (`using`, else rules()). `build_inputs` is `floor` or `full` (queue_build_inputs when None): under
    `full` a build input selects the whole suite; under `floor` it adds nothing, but a changed `uv.lock` adds the tests
    importing a moved package."""
    r = using or rules()
    mode = build_inputs or queue_build_inputs(r)
    inputs = [f for f in files if any(fnmatch.fnmatch(f, glob) for glob in r.build_inputs)]
    if inputs and mode == "full":
        say(f"{inputs[0]}: a build input, which every test reads: the whole suite")
        return list(r.roots)
    lock_moved = "uv.lock" in inputs
    files = [f for f in files if f not in inputs]
    tests = [
        p for p in test_files(r) if not any(fnmatch.fnmatch(p.as_posix(), g) for g in r.exclude)
    ]
    sources = {t: t.read_text(errors="ignore") for t in tests}
    picked: set[str] = set()
    product = False  # a changed path some test can fail on: only a change with none selects zero
    mapped = load_map()
    say(
        f"map of {mapped[0][:12]}"
        if mapped
        else f"no map at {MAP}: a script runs every test that names it"
    )
    if inputs:
        product = True
        if lock_moved:
            if (floor := lock_floor(base, tests, sources)) is None:
                return list(r.roots)
            picked |= floor
        say(f"{inputs[0]}: a build input: the floor, the whole suite runs after the merge")
    ran: set[str] = set()
    moved = moved_since(mapped[0], base) if mapped else set()
    skips = skipped() if mapped else None
    for f in files:
        path = Path(f)
        if by_path := {str(t) for t, text in sources.items() if reads(f, text)}:
            say(f"{f}: {len(by_path)} test files read it by path")
            picked |= by_path
            product = True
        if (
            collects(path, r) and path.exists() and any(under(f, root) for root in r.roots)
        ):  # a test file under a suite root; `tools/test_map_plugin.py` is a plugin, which the name match covers
            picked.add(f)
            product = True
            say(f"{f}: a changed test")
        elif path.name == "conftest.py":  # a nested one: the root's is a build input
            here = path.parent.as_posix()
            setup = [str(t) for t in tests if under(t.as_posix(), here)]
            say(f"{f}: test setup: the {len(setup)} test files under {here}")
            picked.update(setup)
            product = True
        elif non_product(f, r.non_product):
            named = (
                set()
                if path.suffix == ".md"
                else {str(t) for t, text in sources.items() if path.name in text}
            )
            picked |= named
            product = product or bool(named)
            if not (named or by_path):
                say(f"{f}: non-product, and no test reads it")
        elif path.suffix == ".md":
            product = True
            say(f"{f}: prose outside select.non_product: the sweeps read it")
            rows = [row for row in r.doc_tests if any(fnmatch.fnmatch(f, g) for g in row["paths"])]
            for row in rows:
                picked.update(row["tests"])
                say(f"{f}: select.doc_tests: {' '.join(row['tests'])}")
            if not (rows or by_path or r.sweeps):  # no rule reads it: as a file no test names
                home, found = home_tests(f, tests, r.roots)
                say(
                    f"{f}: no sweep, doc_tests row or test reads it: the {len(found)} test files under {home}"
                )
                picked.update(found)
        else:
            product = True
            by_run = executed_by(f, *mapped) if mapped and path.suffix == ".py" else None
            needle = path.stem if path.suffix == ".py" else path.name
            named = {t: text for t, text in sources.items() if needle in text}
            if by_run is not None and f not in moved:
                say(f"{f}: {len(by_run)} tests from the map")
                ran |= by_run
                # the name match stays the floor where the map is blind: a test the map has not seen (new or
                # changed on main since it) and a test the nightly may skip (it has no context)
                floor = {
                    str(t)
                    for t, text in named.items()
                    if str(t) in moved or (skips is None and SKIPS.search(text))
                }
                picked.update(floor)
                skipped_here = set()
                if skips is not None:  # the tests of these files the map's run skipped, by node id
                    skipped_here = {n for n in skips if n.split("::")[0] in {str(t) for t in named}}
                    ran |= skipped_here
                if (
                    not by_run
                    and not floor
                    and not skipped_here
                    and (pkg := package_tests(f, tests, r.roots))
                ):
                    say(f"{f}: no test ran it: the package's {len(pkg)} test files")
                    picked.update(pkg)
                continue
            if mapped and path.suffix == ".py":
                why = (
                    "changed on main since the map"
                    if f in moved
                    else "not in the map, or an import ran its change"
                )
                say(f"{f}: {len(named)} test files name it ({why})")
            else:
                say(f"{f}: {len(named)} test files name it")
            picked.update(str(t) for t in named)
            if not named and not by_path:
                home, found = home_tests(f, tests, r.roots)
                say(f"{f}: no test names it: the {len(found)} test files under {home}")
                picked.update(found)
    if not product:
        say("0 selected: non-product")
        return []
    picked.update(sweep_files(r.sweeps))
    picked.update(n for n in node_files(ran) if n.split("::")[0] not in picked)
    return sorted(picked)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument(
        "base", nargs="?", default="origin/main", help="the ref the change is diffed against"
    )
    given = parser.parse_args(argv).base
    if (found := resolve(given)) is None:
        say(
            f"no diff against {given} nor a merge base with the default branch: fetch origin deeper"
        )
        return 1
    print("\n".join(targets(found[1], found[0])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
