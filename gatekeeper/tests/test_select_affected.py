"""select_affected.py: the tests a change affects from a repo's declared targets; `full` when unsure (#5374)."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "select_affected",
    Path(__file__).resolve().parents[1]
    / "skills"
    / "gatekeeper"
    / "scripts"
    / "select_affected.py",
)
sa = importlib.util.module_from_spec(spec)
sys.modules["select_affected"] = sa
spec.loader.exec_module(sa)

SWIFT = """
full_suite_globs: ["Package.resolved", "**/*.xcconfig"]
ignore_globs: ["**/*.md", "docs/**"]
targets:
  - name: Core
    paths: ["Sources/Core/**", "Tests/CoreTests/**"]
    tests: [CoreTests]
    naming_rules:
      - source: "Sources/Core/{name}.swift"
        test: "Tests/CoreTests/{name}Tests.swift"
        suite: "CoreTests/{name}Tests"
  - name: Feature
    paths: ["Sources/Feature/**"]
    tests: [FeatureTests]
    depends_on: [Core]
  - name: App
    paths: ["App/**"]
    tests: [AppTests]
    depends_on: [Feature]
  - name: Tool
    paths: ["Tool/**"]
    tests: [ToolTests]
"""

WEB = """
targets:
  - name: web
    paths: ["src/**", "tests/**"]
    tests: ["tests/**/*.test.ts"]
    naming_rules:
      - {source: "src/{**dir}/{name}.ts", test: "tests/{**dir}/{name}.test.ts"}
      - {source: "tests/{**dir}/{name}.test.ts", test: "tests/{**dir}/{name}.test.ts"}
"""


def git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def write(root: Path, *paths: str, text: str = "x\n") -> None:
    for path in paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    write(tmp_path, ".agents/affected-tests.yml", text=SWIFT)
    write(tmp_path, "Sources/Core/Money.swift", "Tests/CoreTests/MoneyTests.swift")
    write(tmp_path, "Sources/Core/Plain.swift", "Tool/main.swift", "App/App.swift")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "branch", "base")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str]:
    code = sa.main(list(args))
    return code, capsys.readouterr().out.rstrip("\n")


def pick(capsys: pytest.CaptureFixture[str], *files: str) -> dict:
    code, out = run(capsys, "--files", *files)
    assert code == 0
    return json.loads(out)


def test_leaf_change_narrows_its_target_and_dependents_run_whole(repo, capsys) -> None:
    answer = pick(capsys, "Sources/Core/Money.swift")
    assert answer["mode"] == "selected"
    assert answer["targets"] == ["Core", "Feature", "App"]
    assert answer["suites"] == ["CoreTests/MoneyTests", "FeatureTests", "AppTests"]
    assert answer["unmapped"] == []


def test_a_file_with_no_existing_test_runs_its_target_whole(repo, capsys) -> None:
    answer = pick(capsys, "Sources/Core/Money.swift", "Sources/Core/Plain.swift")
    assert answer["suites"] == ["CoreTests", "FeatureTests", "AppTests"]


def test_a_deleted_source_runs_its_target_whole(repo, capsys) -> None:
    (repo / "Sources/Core/Money.swift").unlink()
    assert pick(capsys, "Sources/Core/Money.swift")["suites"][0] == "CoreTests"


def test_dependencies_run_upward_only(repo, capsys) -> None:
    assert pick(capsys, "App/App.swift")["suites"] == ["AppTests"]
    assert pick(capsys, "Sources/Feature/A.swift")["suites"] == ["FeatureTests", "AppTests"]
    assert pick(capsys, "Tool/main.swift")["suites"] == ["ToolTests"]


def test_a_changed_dependent_runs_whole_even_when_it_could_narrow(repo, capsys) -> None:
    write(
        repo,
        "cycle.yml",
        text=SWIFT.replace("tests: [CoreTests]", "tests: [CoreTests]\n    depends_on: [App]"),
    )
    code, out = run(capsys, "--config", "cycle.yml", "--files", "Sources/Core/Money.swift")
    assert code == 0
    assert json.loads(out)["suites"] == ["CoreTests", "FeatureTests", "AppTests"]


@pytest.mark.parametrize("path", ["Package.resolved", "Config/dev.xcconfig"])
def test_full_suite_globs(repo, capsys, path) -> None:
    answer = pick(capsys, path, "App/App.swift")
    assert answer["mode"] == "full"
    assert path in answer["reason"]
    assert answer["suites"] == []


def test_full_suite_beats_ignore(repo, capsys) -> None:
    write(
        repo, "c.yml", text=SWIFT.replace('"**/*.xcconfig"]', '"**/*.xcconfig", "docs/api.json"]')
    )
    _, out = run(capsys, "--config", "c.yml", "--files", "docs/api.json")
    assert json.loads(out)["mode"] == "full"


def test_ignored_files_select_nothing(repo, capsys) -> None:
    assert pick(capsys, "README.md", "docs/a.png", "Sources/Core/notes.md")["mode"] == "none"


def test_an_unmapped_file_selects_the_full_suite(repo, capsys) -> None:
    answer = pick(capsys, "App/App.swift", "Makefile", "other/x")
    assert answer["mode"] == "full"
    assert answer["unmapped"] == ["Makefile", "other/x"]
    assert "Makefile" in answer["reason"]


def test_a_changed_config_selects_the_full_suite(repo, capsys) -> None:
    write(repo, "c.yml", text=SWIFT.replace('"docs/**"', '"**"'))
    _, out = run(capsys, "--config", "c.yml", "--files", "c.yml")
    assert json.loads(out)["mode"] == "full"


def test_targets_without_tests_select_the_full_suite(repo, capsys) -> None:
    write(repo, "c.yml", text="targets: [{name: lib, paths: ['lib/**'], tests: []}]")
    _, out = run(capsys, "--config", "c.yml", "--files", "lib/a")
    assert json.loads(out)["mode"] == "full"


def test_path_mapping_and_test_globs(repo, capsys) -> None:
    write(repo, "web.yml", text=WEB)
    write(repo, "src/a.ts", "src/x/y/b.ts", "src/c.ts", "tests/a.test.ts", "tests/x/y/b.test.ts")
    write(repo, "tests/other.test.ts")

    def suites(*files: str) -> list[str]:
        return json.loads(run(capsys, "--config", "web.yml", "--files", *files)[1])["suites"]

    assert suites("src/a.ts", "./src/x/y/b.ts") == ["tests/a.test.ts", "tests/x/y/b.test.ts"]
    assert suites("tests/x/y/b.test.ts") == ["tests/x/y/b.test.ts"]
    whole = ["tests/a.test.ts", "tests/other.test.ts", "tests/x/y/b.test.ts"]
    assert suites("src/c.ts") == whole


def test_a_tests_glob_matching_nothing_selects_the_full_suite(repo, capsys) -> None:
    write(
        repo,
        "c.yml",
        text="targets: [{name: a, paths: [a], tests: ['none/*']}, {name: b, paths: [b], tests: [t]}]",
    )
    _, out = run(capsys, "--config", "c.yml", "--files", "a", "b")
    assert json.loads(out)["mode"] == "full"
    assert "matches no file" in json.loads(out)["reason"]


@pytest.mark.parametrize(
    ("glob", "path", "hit"),
    [
        ("*.md", "a.md", True),
        ("*.md", "d/a.md", False),
        ("**/*.md", "a.md", True),
        ("docs/", "docs/a/b", True),
        ("a?c", "a/c", False),
        ("app/[id]/*", "app/[id]/page", True),
        ("app/[id]/*", "app/i/page", False),
        ("a.b", "axb", False),
        ("{x}/{x}.go", "a/a.go", True),
        ("{x}/{x}.go", "a/b.go", False),
    ],
)
def test_glob(glob, path, hit) -> None:
    assert bool(sa.compile_glob(glob).fullmatch(path)) is hit


def test_formats(repo, capsys) -> None:
    files = ("--files", "Sources/Feature/A.swift")
    template = ("--template", "--only-testing:{suite}")
    assert run(capsys, "--format", "lines", *template, *files)[1] == (
        "--only-testing:FeatureTests\n--only-testing:AppTests"
    )
    assert run(capsys, "--format", "args", *template, *files)[1] == (
        "--only-testing:FeatureTests --only-testing:AppTests"
    )
    assert run(capsys, "--format", "args", "--template", "--filter {suite}", *files)[1] == (
        "--filter FeatureTests --filter AppTests"
    )


def test_args_quote_a_suite_with_a_space(repo, capsys) -> None:
    write(repo, "c.yml", text="targets: [{name: a, paths: ['a/**'], tests: ['My Tests']}]")
    _, out = run(capsys, "--config", "c.yml", "--format", "args", "--files", "a/x")
    assert out == "'My Tests'"


@pytest.mark.parametrize("form", ["lines", "args"])
def test_only_none_prints_nothing(repo, capsys, form) -> None:
    assert run(capsys, "--format", form, "--files", "README.md")[1] == ""
    assert run(capsys, "--format", form, "--files", "Makefile")[1] == "__FULL__"
    assert run(capsys, "--format", form, "--full-token", "ALL", "--files", "Makefile")[1] == "ALL"


def test_stdin(repo, capsys, monkeypatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("App/App.swift\n\n"))
    assert json.loads(run(capsys)[1])["suites"] == ["AppTests"]
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert json.loads(run(capsys)[1])["mode"] == "full"


def test_base_counts_commits_uncommitted_and_untracked(repo, capsys) -> None:
    def suites() -> list[str]:
        return json.loads(run(capsys, "--base", "base")[1])["suites"]

    assert json.loads(run(capsys, "--base", "base")[1])["mode"] == "none"
    (repo / "App/App.swift").write_text("y\n")
    git(repo, "commit", "-qam", "app")
    assert suites() == ["AppTests"]
    (repo / "Tool/main.swift").write_text("y\n")
    assert suites() == ["AppTests", "ToolTests"]
    write(repo, "stray.txt")
    assert json.loads(run(capsys, "--base", "base")[1])["unmapped"] == ["stray.txt"]


def test_base_counts_a_move_under_both_names(repo, capsys) -> None:
    git(repo, "mv", "Tool/main.swift", "App/main.swift")
    git(repo, "commit", "-qm", "move")
    assert json.loads(run(capsys, "--base", "base")[1])["suites"] == ["AppTests", "ToolTests"]


def test_base_ignores_what_the_base_added_since(repo, capsys) -> None:
    git(repo, "switch", "-qc", "topic")
    git(repo, "switch", "-q", "base")
    write(repo, "Makefile")
    git(repo, "add", "Makefile")
    git(repo, "commit", "-qm", "base moves")
    git(repo, "switch", "-q", "topic")
    assert json.loads(run(capsys, "--base", "base")[1])["mode"] == "none"


def test_base_from_a_subdirectory(repo, capsys, monkeypatch) -> None:
    write(repo, "Tool/new.swift")
    monkeypatch.chdir(repo / "App")
    assert json.loads(run(capsys, "--base", "base")[1])["suites"] == ["ToolTests"]


@pytest.mark.parametrize("base", ["nope", "--octopus"])
def test_a_git_failure_selects_the_full_suite(repo, capsys, base) -> None:
    code, out = run(capsys, f"--base={base}")
    assert code == 0
    assert json.loads(out)["mode"] == "full"
    assert "git failed" in json.loads(out)["reason"]


ONE = "targets: [{name: a, paths: [a], tests: [t]%s}]"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[", "can't read"),
        ("[a]", "must be a mapping"),
        ("targets: []", "non-empty list"),
        ("full_suit_globs: []\ntargets: []", "unknown key: full_suit_globs"),
        ("targets: [{name: a, paths: [a]}]", "lacks: tests"),
        ("targets: [{name: a, paths: a, tests: [t]}]", "list of non-empty strings"),
        (ONE % ", depends_on: [b]", "names no target: b"),
        (ONE % ", paths: [b]", "repeated key: paths"),
        (ONE % ", naming_rules: {}", "naming_rules must be a list"),
        ("full_suite_globs: ['*.{yml,json}']\n" + ONE % "", "list each alternative"),
        (ONE % ", naming_rules: [{source: '{a}', test: '{b}'}]", "source lacks: b"),
        (
            "targets: [{name: a, paths: [a], tests: [t]}, {name: a, paths: [b], tests: [t]}]",
            "two targets are named: a",
        ),
    ],
)
def test_invalid_config_is_refused_with_a_full_answer(repo, capsys, text, message) -> None:
    write(repo, "bad.yml", text=text)
    code, out = run(capsys, "--config", "bad.yml", "--files", "a")
    assert code == 2
    assert json.loads(out)["mode"] == "full"
    assert message in json.loads(out)["reason"]


def test_a_missing_config_is_refused(repo, capsys) -> None:
    assert run(capsys, "--config", "no.yml", "--format", "args", "--files", "a") == (2, "__FULL__")


@pytest.mark.parametrize(
    "args",
    [
        ["--template", "x"],
        ["--template", "'{suite}"],
        ["--full-token", ""],
        ["--base", "a", "--files", "b"],
        ["--files"],
    ],
)
def test_usage_errors(repo, args) -> None:
    with pytest.raises(SystemExit) as error:
        sa.main(args)
    assert error.value.code == 2


@pytest.mark.parametrize("language", [0, 1])
def test_the_docs_examples_load(tmp_path, language) -> None:
    doc = Path(__file__).resolve().parents[1] / "skills/gatekeeper/references/select-affected.md"
    write(tmp_path, "c.yml", text=doc.read_text().split("```yaml\n")[language + 1].split("```")[0])
    assert sa.load(tmp_path / "c.yml").targets


def test_each_suite_says_which_change_picked_it(repo, capsys) -> None:
    answer = pick(capsys, "Sources/Core/Money.swift", "App/App.swift")
    assert answer["suite_reasons"] == {
        "CoreTests/MoneyTests": ["naming rule of Core for Sources/Core/Money.swift"],
        "FeatureTests": ["Feature depends on Core, changed: Sources/Core/Money.swift"],
        "AppTests": [
            "App changed: App/App.swift",
            "App depends on Core, changed: Sources/Core/Money.swift",
        ],
    }
    assert answer["full_files"] == []


def test_full_names_the_files_that_caused_it(repo, capsys) -> None:
    answer = pick(capsys, "App/App.swift", "Package.resolved", "Makefile")
    assert answer["full_files"] == ["Package.resolved", "Makefile"]
    assert pick(capsys, ".agents/affected-tests.yml")["full_files"] == [
        ".agents/affected-tests.yml"
    ]
    write(repo, "c.yml", text="targets: [{name: a, paths: [a], tests: []}]")
    _, out = run(capsys, "--config", "c.yml", "--files", "a")
    assert json.loads(out)["full_files"] == ["a"]
    write(repo, "g.yml", text="targets: [{name: a, paths: [a], tests: ['none/*']}]")
    _, out = run(capsys, "--config", "g.yml", "--files", "a")
    assert json.loads(out)["full_files"] == ["a"]


def test_args_reports_reasons_on_stderr(repo, capsys) -> None:
    assert sa.main(["--format", "args", "--files", "App/App.swift"]) == 0
    assert "AppTests: App changed: App/App.swift" in capsys.readouterr().err


def test_the_documented_swift_config_covers_tests_and_helpers(
    tmp_path, capsys, monkeypatch
) -> None:
    doc = Path(__file__).resolve().parents[1] / "skills/gatekeeper/references/select-affected.md"
    write(tmp_path, "c.yml", text=doc.read_text().split("```yaml\n")[1].split("```")[0])
    write(tmp_path, "Tests/CoreTests/MoneyTests.swift", "Tests/CoreTests/Fakes.swift")
    write(tmp_path, "Tests/Support/Clock.swift")
    monkeypatch.chdir(tmp_path)

    def suites(path: str) -> list[str]:
        return json.loads(run(capsys, "--config", "c.yml", "--files", path)[1])["suites"]

    assert suites("Tests/CoreTests/MoneyTests.swift") == ["CoreTests/MoneyTests", "AppTests"]
    assert suites("Tests/CoreTests/Fakes.swift") == ["CoreTests", "AppTests"]
    assert suites("Tests/Support/Clock.swift") == ["CoreTests", "AppTests"]


def test_base_counts_a_deleted_file(repo, capsys) -> None:
    git(repo, "rm", "-q", "Tool/main.swift")
    git(repo, "commit", "-qm", "delete")
    assert json.loads(run(capsys, "--base", "base")[1])["suites"] == ["ToolTests"]


# #5377: templates, cap, platforms, generated graph, skips, known suites, extras

MONEY = "Sources/Core/Money.swift"
NARROW = ["CoreTests/MoneyTests", "FeatureTests", "AppTests"]


def ask(capsys, *args: str, config: str = SWIFT, files: tuple[str, ...] = (MONEY,)) -> dict:
    write(Path.cwd(), "c.yml", text=config)
    code, out = run(capsys, "--config", "c.yml", *args, "--files", *files)
    assert code == 0, out
    return json.loads(out)


def emit(root: Path, output: str, code: int = 0, name: str = "gen.py") -> str:
    """A command that prints `output` and exits `code`, as a config value."""
    write(root, name, text=f"import sys\nsys.stdout.write({output!r})\nsys.exit({code})\n")
    return json.dumps(f"{sys.executable} {name}")


def test_a_target_template_wraps_its_own_suites(repo, capsys) -> None:
    text = SWIFT.replace(
        "tests: [AppTests]", "tests: [AppTests, 'Flows/login()']\n    template: '-only {suite}'"
    )
    write(repo, "c.yml", text=text)
    args = ("--config", "c.yml", "--template", "--filter={suite}", "--files", MONEY)
    assert run(capsys, "--format", "lines", *args)[1].splitlines() == [
        "--filter=CoreTests/MoneyTests",
        "--filter=FeatureTests",
        "-only AppTests",
        "-only Flows/login()",
    ]
    assert run(capsys, "--format", "args", *args)[1] == (
        "--filter=CoreTests/MoneyTests --filter=FeatureTests -only AppTests -only 'Flows/login()'"
    )
    assert json.loads(run(capsys, *args)[1])["suite_templates"] == {
        "AppTests": ["-only {suite}"],
        "Flows/login()": ["-only {suite}"],
    }


def test_a_suite_two_targets_declare_takes_both_templates(repo, capsys) -> None:
    text = (
        "targets: [{name: a, paths: [f], tests: [t], template: 'a:{suite}'},"
        " {name: b, paths: [f], tests: [t]}]"
    )
    write(repo, "c.yml", text=text)
    out = run(capsys, "--config", "c.yml", "--format", "args", "--files", "f")[1]
    assert out == "a:t t"


def test_no_new_keys_when_no_feature_is_used(repo, capsys) -> None:
    assert set(ask(capsys)) == {
        "mode",
        "reason",
        "targets",
        "suites",
        "unmapped",
        "suite_reasons",
        "full_files",
    }


@pytest.mark.parametrize("where", ["config", "flag", "flag-over-config"])
def test_max_suites(repo, capsys, where) -> None:
    def at(cap: int) -> dict:
        if where == "config":
            return ask(capsys, config=f"max_suites: {cap}\n" + SWIFT)
        config = "max_suites: 1\n" + SWIFT if where == "flag-over-config" else SWIFT
        return ask(capsys, "--max-suites", str(cap), config=config)

    assert at(3)["suites"] == NARROW
    over = at(2)
    assert over["mode"] == "full"
    assert over["reason"] == "3 suites selected, more than max_suites 2"
    assert over["suites"] == [] and over["full_files"] == [MONEY]


def test_max_suites_counts_after_extras_and_skips(repo, capsys) -> None:
    cap = ("--max-suites", "3")
    assert ask(capsys, *cap, "--extra-suite", "Smoke")["mode"] == "full"
    skipped = ask(
        capsys, *cap, "--extra-suite", "Smoke", config="skip_suites: [AppTests]\n" + SWIFT
    )
    assert skipped["suites"] == ["CoreTests/MoneyTests", "FeatureTests", "Smoke"]


PLATFORMS = "platforms: {App: [ios], Feature: [ios, mac], CoreTests: [linux]}\n"


@pytest.mark.parametrize(
    ("platform", "suites"),
    [
        ("ios", ["FeatureTests", "AppTests"]),
        ("mac", ["FeatureTests"]),
        ("linux", ["CoreTests/MoneyTests"]),
    ],
)
def test_platform_keeps_its_suites(repo, capsys, platform, suites) -> None:
    answer = ask(capsys, "--platform", platform, config=PLATFORMS + SWIFT)
    assert answer["suites"] == suites
    assert list(answer["suite_reasons"]) == suites


def test_a_suite_entry_beats_its_target_and_unassigned_runs_everywhere(repo, capsys) -> None:
    text = "platforms: {App: [ios], AppTests: [mac]}\n" + SWIFT
    assert ask(capsys, "--platform", "mac", config=text)["suites"] == NARROW
    assert ask(capsys, "--platform", "ios", config=text)["suites"] == NARROW[:2]
    assert ask(capsys, "--platform", "ios")["suites"] == NARROW


def test_platform_with_nothing_left_is_none(repo, capsys) -> None:
    text = "platforms: {App: [ios], Tool: [linux]}\n" + SWIFT
    answer = ask(capsys, "--platform", "linux", config=text, files=("App/App.swift",))
    assert answer["mode"] == "none"
    assert answer["reason"] == "no selected suite runs on platform linux"
    assert answer["suites"] == []


def test_an_unknown_platform_is_full(repo, capsys) -> None:
    answer = ask(capsys, "--platform", "ois", config=PLATFORMS + SWIFT)
    assert answer["mode"] == "full" and "ois" in answer["reason"]


def test_platforms_from_a_file_and_a_change_to_it_is_full(repo, capsys) -> None:
    write(repo, "p.yml", text="App: [ios]\n")
    text = "platforms: p.yml\n" + SWIFT
    assert ask(capsys, "--platform", "ios", config=text)["suites"] == NARROW
    assert ask(capsys, config=text, files=("p.yml",))["reason"] == (
        "the selector's config changed: p.yml"
    )


GRAPH = json.dumps({"targets": [{"name": "lib", "paths": ["lib/**"], "tests": ["LibTests"]}]})


@pytest.mark.parametrize(
    "output", [GRAPH, "targets:\n- {name: lib, paths: ['lib/**'], tests: [LibTests]}\n"]
)
def test_graph_command_supplies_the_targets(repo, capsys, output) -> None:
    answer = ask(capsys, config=f"graph_command: {emit(repo, output)}", files=("lib/a",))
    assert answer["suites"] == ["LibTests"]


def test_graph_command_runs_at_the_repo_root(repo, capsys, monkeypatch) -> None:
    write(repo, ".agents/affected-tests.yml", text=f"graph_command: {emit(repo, GRAPH)}")
    monkeypatch.chdir(repo / "App")
    assert json.loads(run(capsys, "--files", "lib/a")[1])["suites"] == ["LibTests"]


@pytest.mark.parametrize(
    ("output", "exit_code", "message"),
    [
        (GRAPH, 3, "graph_command exited 3"),
        ("[", 0, "graph_command output"),
        ("[a]", 0, "must be a mapping"),
        ("targets: []", 0, "non-empty list"),
        ("targets: [{name: a}]", 0, "lacks: paths"),
    ],
)
def test_a_failing_graph_command_is_full(repo, capsys, output, exit_code, message) -> None:
    answer = ask(capsys, config=f"graph_command: {emit(repo, output, exit_code)}")
    assert answer["mode"] == "full"
    assert message in answer["reason"]


def test_a_missing_graph_tool_is_full(repo, capsys) -> None:
    answer = ask(capsys, config="graph_command: no-such-generator --json")
    assert answer["mode"] == "full"
    assert "graph_command failed" in answer["reason"]


def test_a_hanging_graph_command_is_full(repo, capsys, monkeypatch) -> None:
    monkeypatch.setattr(sa, "COMMAND_TIMEOUT", 0.2)
    write(repo, "slow.py", text="import time\ntime.sleep(30)\n")
    answer = ask(capsys, config=f"graph_command: {json.dumps(sys.executable + ' slow.py')}")
    assert answer["mode"] == "full" and "timed out" in answer["reason"]


def test_skip_list_from_config_and_file(repo, capsys) -> None:
    write(repo, "skip.txt", text="# flaky\n\n  AppTests  \n")
    text = "skip_suites: [FeatureTests]\n" + SWIFT
    answer = ask(capsys, "--skip-file", "skip.txt", config=text)
    assert answer["mode"] == "selected"
    assert answer["suites"] == ["CoreTests/MoneyTests"]
    assert answer["skipped"] == ["FeatureTests", "AppTests"]
    assert list(answer["suite_reasons"]) == ["CoreTests/MoneyTests"]


def test_skipping_a_bundle_skips_what_is_nested_in_it(repo, capsys) -> None:
    assert ask(capsys, config="skip_suites: [CoreTests]\n" + SWIFT)["suites"] == NARROW[1:]
    assert ask(capsys, config="skip_suites: [Core]\n" + SWIFT)["suites"] == NARROW


def test_skipping_everything_is_none_and_names_it(repo, capsys) -> None:
    text = "skip_suites: [AppTests]\n" + SWIFT
    answer = ask(capsys, config=text, files=("App/App.swift",))
    assert answer["mode"] == "none"
    assert answer["reason"] == "every selected suite is skipped: AppTests"
    assert answer["skipped"] == ["AppTests"] and answer["suites"] == []
    out = run(capsys, "--config", "c.yml", "--format", "args", "--files", "App/App.swift")[1]
    assert out == ""


def test_a_changed_skip_or_known_file_is_full(repo, capsys) -> None:
    write(repo, "list.txt", text="AppTests\n")
    for flag in ("--skip-file", "--known-suites"):
        # unmapped would be `full` too, so the file is ignored here
        config = SWIFT.replace('"docs/**"', '"docs/**", "list.txt"')
        answer = ask(capsys, flag, "list.txt", config=config, files=("list.txt",))
        assert answer["reason"] == "the selector's config changed: list.txt"


@pytest.mark.parametrize("flag", ["--skip-file", "--known-suites"])
def test_a_missing_list_file_is_refused_with_full(repo, capsys, flag) -> None:
    code, out = run(capsys, flag, "none.txt", "--files", MONEY)
    assert code == 2
    assert json.loads(out)["mode"] == "full"


@pytest.mark.parametrize("source", ["config", "command", "file"])
def test_known_suites(repo, capsys, source) -> None:
    def against(*known: str) -> dict:
        if source == "config":
            return ask(capsys, config=f"known_suites: {json.dumps(list(known))}\n" + SWIFT)
        if source == "command":
            command = emit(repo, "".join(f"{name}\n" for name in known))
            return ask(capsys, config=f"known_suites_command: {command}\n" + SWIFT)
        write(repo, "known.txt", text="".join(f"{name}\n" for name in known))
        return ask(capsys, "--known-suites", "known.txt")

    assert against(*NARROW)["suites"] == NARROW
    missing = against(*NARROW[:2])
    assert missing["mode"] == "full"
    assert missing["reason"] == "selected suite(s) not among the known suites: AppTests"
    assert missing["full_files"] == [MONEY]


def test_a_parent_of_a_known_suite_exists_but_a_child_does_not(repo, capsys) -> None:
    write(repo, "known.txt", text="CoreTests/A\nFeatureTests/B\nAppTests\n")
    flag = ("--known-suites", "known.txt")
    assert ask(capsys, *flag, files=("Sources/Core/Plain.swift",))["mode"] == "selected"
    assert "CoreTests/MoneyTests" in ask(capsys, *flag)["reason"]


def test_known_suites_checks_what_the_runner_gets(repo, capsys) -> None:
    text = "skip_suites: [AppTests]\nplatforms: {Feature: [mac], App: [ios]}\n" + SWIFT
    write(repo, "known.txt", text="CoreTests/MoneyTests\n")
    answer = ask(capsys, "--known-suites", "known.txt", "--platform", "ios", config=text)
    assert answer["suites"] == ["CoreTests/MoneyTests"]


def test_a_failing_known_suites_command_is_full(repo, capsys) -> None:
    command = emit(repo, "AppTests\n", 1)
    answer = ask(capsys, config=f"known_suites_command: {command}\n" + SWIFT)
    assert answer["mode"] == "full"
    assert "known_suites_command exited 1" in answer["reason"]
    assert answer["full_files"] == [MONEY]


def test_a_list_file_skips_blank_and_comment_lines(tmp_path) -> None:
    write(tmp_path, "l.txt", text="# a\n\n  #b\n c \n")
    assert sa.read_names(tmp_path / "l.txt") == ["c"]


def test_extra_suites_are_appended_once_with_a_reason(repo, capsys) -> None:
    answer = ask(capsys, "--extra-suite", "Smoke", "--extra-suite", "AppTests")
    assert answer["suites"] == [*NARROW, "Smoke"]
    assert answer["suite_reasons"]["Smoke"] == ["extra-suite"]
    assert answer["suite_reasons"]["AppTests"][-1] == "extra-suite"


def test_an_extra_suite_promotes_none_and_leaves_full(repo, capsys) -> None:
    extra = ("--extra-suite", "Smoke")
    answer = ask(capsys, *extra, files=("README.md",))
    assert answer["mode"] == "selected" and answer["suites"] == ["Smoke"]
    assert answer["reason"] == "extra-suite; every changed file is ignored"
    full = ask(capsys, *extra, files=("Makefile",))
    assert full["mode"] == "full" and full["suites"] == []


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("max_suites: 0", "whole number"),
        ("max_suites: true", "whole number"),
        ("platforms: [a]", "must map"),
        ("platforms: {a: ios}", "platforms.a"),
        ("skip_suites: a", "skip_suites"),
        ("known_suites: [a]\nknown_suites_command: x", "not both"),
        ("graph_command: x", "exactly one"),
    ],
)
def test_invalid_new_keys_are_refused(repo, capsys, text, message) -> None:
    write(repo, "bad.yml", text=f"{text}\n{ONE % ''}")
    code, out = run(capsys, "--config", "bad.yml", "--files", "a")
    assert code == 2
    assert message in json.loads(out)["reason"]


@pytest.mark.parametrize("template", ["x", "'{suite}"])
def test_an_invalid_target_template_is_refused(repo, capsys, template) -> None:
    write(repo, "bad.yml", text=ONE % f", template: {json.dumps(template)}")
    code, out = run(capsys, "--config", "bad.yml", "--files", "a")
    assert code == 2 and "targets[0].template" in json.loads(out)["reason"]


def test_a_config_with_neither_targets_nor_graph_command(repo, capsys) -> None:
    write(repo, "bad.yml", text="max_suites: 1")
    assert run(capsys, "--config", "bad.yml", "--files", "a")[0] == 2


@pytest.mark.parametrize("args", [["--max-suites", "0"], ["--extra-suite", ""], ["--platform", ""]])
def test_new_usage_errors(repo, args) -> None:
    with pytest.raises(SystemExit) as error:
        sa.main([*args, "--files", "a"])
    assert error.value.code == 2


MAPPED = """
file_tests_command: cat map.json
targets:
  - name: lib
    paths: ["lib/**"]
    tests: ["lib_tests/*_test.x"]
  - name: shop
    paths: ["shop/**"]
    tests: ["shop/*_test.x"]
    depends_on: [lib]
"""
CART, INVOICE = "shop/cart_test.x", "shop/invoice_test.x"
EVERYTHING = ["lib_tests/money_test.x", CART, INVOICE, "shop/other_test.x"]


def stamp(**ago: float) -> str:
    return (datetime.now(UTC) - timedelta(**ago)).isoformat()


def put_map(root: Path, files: object = None, **top: object) -> None:
    content = {"generated_at": stamp(), "files": files} if not top else {**top, "files": files}
    write(root, "map.json", text=json.dumps(content))


@pytest.fixture
def lib(repo: Path) -> Path:
    write(repo, ".agents/affected-tests.yml", text=MAPPED)
    write(repo, "lib/money.x", "lib/new.x", *EVERYTHING)
    put_map(repo, {"lib/money.x": [CART, INVOICE]})
    return repo


def test_a_mapped_file_selects_only_its_tests(lib, capsys) -> None:
    answer = pick(capsys, "lib/money.x")
    assert answer["mode"] == "selected"
    assert answer["suites"] == [CART, INVOICE]
    assert answer["targets"] == ["lib", "shop"]
    assert answer["suite_reasons"][CART] == ["file-tests map for lib/money.x"]
    assert answer["reason"] == "changed: lib"


@pytest.mark.parametrize(
    "command", [None, "cat missing.json", "git no-such-verb", "no-such-program"]
)
def test_no_map_and_a_failing_command_select_as_before(lib, capsys, command) -> None:
    line = f"file_tests_command: {command}" if command else ""
    write(
        lib,
        ".agents/affected-tests.yml",
        text=MAPPED.replace("file_tests_command: cat map.json", line),
    )
    answer = pick(capsys, "lib/money.x")
    assert answer["suites"] == EVERYTHING
    assert ("file-tests map not used" in answer["reason"]) == bool(command)


def test_a_file_the_map_lacks_falls_back_beside_one_it_lists(lib, capsys) -> None:
    write(lib, "shop/price.x")
    put_map(lib, {"shop/price.x": [CART]})
    assert pick(capsys, "shop/price.x", "lib/new.x")["suites"] == EVERYTHING
    # the listed test stays selected though nothing else reaches it
    put_map(lib, {"lib/money.x": [CART]})
    write(lib, "shop/tag.x")
    answer = pick(capsys, "lib/money.x", "shop/tag.x")
    assert answer["suites"] == EVERYTHING[1:]
    assert "file-tests map for lib/money.x" in answer["suite_reasons"][CART]
    assert "file-tests map for lib/money.x" not in answer["suite_reasons"][INVOICE]


@pytest.mark.parametrize(
    "files",
    [
        {},
        {"lib/money.x": []},
        {"lib/money.x": [CART, "shop/gone_test.x"]},
        {"lib/money.x": ["lib/new.x"]},
    ],
)
def test_an_entry_that_cannot_be_trusted_falls_back(lib, capsys, files) -> None:
    put_map(lib, files)
    assert pick(capsys, "lib/money.x")["suites"] == EVERYTHING


def test_a_deleted_source_ignores_its_map_entry(lib, capsys) -> None:
    (lib / "lib/money.x").unlink()
    assert pick(capsys, "lib/money.x")["suites"] == EVERYTHING


def test_a_changed_test_runs_itself_whatever_the_map_says(lib, capsys) -> None:
    put_map(lib, {CART: [INVOICE]})
    assert pick(capsys, CART)["suites"] == [INVOICE, CART]


def test_a_rule_names_the_suite_of_a_mapped_test(repo, capsys) -> None:
    rule = """
      - source: "Tests/CoreTests/{name}Tests.swift"
        test: "Tests/CoreTests/{name}Tests.swift"
        suite: "CoreTests/{name}Tests"
"""
    put_map(repo, {"Sources/Core/Plain.swift": ["Tests/CoreTests/MoneyTests.swift"]})
    config = "file_tests_command: cat map.json\n" + SWIFT
    write(repo, "c.yml", text=config.replace("  - name: Feature", rule[1:] + "  - name: Feature"))
    _, out = run(capsys, "--config", "c.yml", "--files", "Sources/Core/Plain.swift")
    assert json.loads(out)["suites"] == ["CoreTests/MoneyTests"]
    # without that rule the runner has no name for the file, so the target runs
    write(repo, "c.yml", text=config)
    _, out = run(capsys, "--config", "c.yml", "--files", "Sources/Core/Plain.swift")
    assert json.loads(out)["suites"] == ["CoreTests", "FeatureTests", "AppTests"]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        "[]",
        pytest.param("[" * 100_000, id="deeply_nested"),
        '{"generated_at": "NOW"}',
        '{"generated_at": "NOW", "files": []}',
        '{"generated_at": "NOW", "files": {"lib/money.x": "shop/cart_test.x"}}',
        '{"generated_at": "NOW", "files": {"lib/money.x": [1]}}',
        '{"generated_at": "NOW", "files": {"lib/money.x": [""]}}',
        '{"generated_at": "NOW", "extra": 1, "files": {"lib/money.x": ["shop/cart_test.x"]}}',
        (
            '{"generated_at": "NOW", "files": {"lib/money.x": ["shop/invoice_test.x"],'
            ' "lib/money.x": ["shop/cart_test.x"]}}'
        ),
        '{"files": {"lib/money.x": ["shop/cart_test.x"]}}',
        '{"generated_at": "yesterday", "files": {"lib/money.x": ["shop/cart_test.x"]}}',
        '{"generated_at": "2026-01-01T00:00:00", "files": {"lib/money.x": ["shop/cart_test.x"]}}',
        '{"generated_at": 1, "files": {"lib/money.x": ["shop/cart_test.x"]}}',
        '{"commit": "HEAD", "files": {"lib/money.x": ["shop/cart_test.x"]}}',
        '{"commit": "0123456789", "files": {"lib/money.x": ["shop/cart_test.x"]}}',
    ],
)
def test_a_malformed_map_is_not_used(lib, capsys, text) -> None:
    write(lib, "map.json", text=text.replace("NOW", stamp()))
    answer = pick(capsys, "lib/money.x")
    assert answer["suites"] == EVERYTHING
    assert "file-tests map not used: file_tests_command output" in answer["reason"]


@pytest.mark.parametrize(
    ("max_age", "ago", "used"),
    [
        (None, {"days": 6}, True),
        (None, {"days": 8}, False),
        ("2h", {"minutes": 110}, True),
        ("2h", {"minutes": 130}, False),
        ("30m", {"minutes": 40}, False),
        ("9d", {"days": 8}, True),
        (None, {"minutes": -2}, True),
        (None, {"hours": -1}, False),
    ],
)
def test_the_map_has_a_max_age(lib, capsys, max_age, ago, used) -> None:
    if max_age:
        write(lib, ".agents/affected-tests.yml", text=f"file_tests_max_age: {max_age}\n" + MAPPED)
    put_map(lib, {"lib/money.x": [CART]}, generated_at=stamp(**ago))
    assert pick(capsys, "lib/money.x")["suites"] == ([CART] if used else EVERYTHING)


def commit(root: Path, date: str | None = None) -> str:
    env = {**os.environ, "GIT_COMMITTER_DATE": date} if date else None
    command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*command, "commit", "--allow-empty", "-qm", "c"], cwd=root, check=True, env=env)
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
    )
    return head.stdout.strip()


def test_a_commit_dates_the_map_and_must_be_in_history(lib, capsys) -> None:
    entry = {"lib/money.x": [CART]}

    def suites(**top: object) -> list[str]:
        put_map(lib, entry, **top)
        return pick(capsys, "lib/money.x")["suites"]

    old = commit(lib, "2001-01-01T00:00:00Z")
    fresh = commit(lib)
    assert suites(commit=fresh) == [CART]
    assert suites(commit=old) == EVERYTHING
    # the older of the two dates the map
    assert suites(commit=old, generated_at=stamp()) == EVERYTHING
    assert suites(commit=fresh, generated_at=stamp(days=8)) == EVERYTHING
    git(lib, "checkout", "-qb", "side")
    side = commit(lib)
    git(lib, "checkout", "-q", "main")
    assert suites(commit=side) == EVERYTHING


def test_a_mapped_file_cannot_hide_one_that_reaches_no_test(lib, capsys) -> None:
    write(
        lib,
        ".agents/affected-tests.yml",
        text=MAPPED + "  - {name: support, paths: ['support/**'], tests: []}\n",
    )
    write(lib, "support/h.x")
    answer = pick(capsys, "lib/money.x", "support/h.x")
    assert answer["mode"] == "full"
    assert answer["reason"] == "the affected targets declare no tests: support"


def test_the_map_does_not_rescue_a_file_no_target_owns(lib, capsys) -> None:
    write(lib, "Makefile")
    put_map(lib, {"Makefile": [CART]})
    assert pick(capsys, "Makefile")["mode"] == "full"


@pytest.mark.parametrize(
    "line",
    [
        "file_tests_max_age: 7d",
        "file_tests_command: ''",
        "file_tests_command: x\nfile_tests_max_age: 0d",
        "file_tests_command: x\nfile_tests_max_age: 7",
        "file_tests_command: x\nfile_tests_max_age: 1w",
    ],
)
def test_bad_file_tests_config(repo, capsys, line) -> None:
    write(repo, "c.yml", text=f"{line}\ntargets: [{{name: a, paths: [a], tests: [t]}}]\n")
    code, out = run(capsys, "--config", "c.yml", "--files", "a")
    assert code == 2
    assert json.loads(out)["mode"] == "full"
