"""select_affected.py: the tests a change affects from a repo's declared targets; `full` when unsure (#5374)."""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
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
