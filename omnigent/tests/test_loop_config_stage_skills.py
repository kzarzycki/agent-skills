"""`workflow.stage_skills` in `.agents/loop.yml` (#4681; `.gatekeeper.yml`'s `practice:` before): its schema, which
loop_config.py's `check` validates, and that check's light PBT PR CI contract (#4225), which gatekeeper's
`check setup` ran on `practice.test` before. The workflow cases are #4225's, unchanged."""

from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

SCRIPT = (
    Path(__file__).parents[2]
    / "agents"
    / "skills"
    / "orchestrating-agents"
    / "scripts"
    / "loop_config.py"
)
_spec = importlib.util.spec_from_file_location("loop_config_stage_skills", SCRIPT)
assert _spec and _spec.loader
loop_config = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(loop_config)


def repo_with(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: dict[str, str]) -> Path:
    """A git checkout holding `files`, with a home of its own (no setup or machine loop.yml), as the working directory."""
    repo, home = tmp_path / "repo", tmp_path / "home"
    repo.mkdir()
    home.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(repo)
    return repo


def run_check(repo: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    """`loop_config.py check` on `repo`, its exit code and what it said on both streams."""
    code = loop_config.main(["check", "--repo", str(repo)])
    said = capsys.readouterr()
    return code, said.out + said.err


def stage_skills_yml(skills: str) -> str:
    return f"workflow:\n  stage_skills:\n{skills}"


@pytest.mark.parametrize(
    "yaml_val, expected",
    [
        ("property-testing", "property-testing"),
        ('"none"', "none"),
        ("none", "none"),
        ("external/heavy-pbt", "external/heavy-pbt"),
        ("[tdd, property-testing]", ["tdd", "property-testing"]),
    ],
)
def test_stage_skills_test_accepts_string_none_and_non_empty_list(
    yaml_val: str, expected: Any
) -> None:
    data = yaml.safe_load(stage_skills_yml(f"    test: {yaml_val}\n"))
    assert loop_config.validate(data, ".agents/loop.yml", "repo") == {
        "workflow": {"stage_skills": {"test": expected}}
    }


@pytest.mark.parametrize(
    "py_val",
    ["", "   ", [], [""], ["  "], ["tdd", 123], 123, True, {"skill": "property-testing"}],
)
def test_stage_skills_test_refuses_malformed_types_and_empty_values(py_val: Any) -> None:
    with pytest.raises(loop_config.ConfigError, match=r"workflow\.stage_skills\.test"):
        loop_config.validate(
            {"workflow": {"stage_skills": {"test": py_val}}}, ".agents/loop.yml", "repo"
        )


def test_stage_skills_refuses_an_unknown_stage_naming_the_key() -> None:
    with pytest.raises(
        loop_config.ConfigError,
        match=r"workflow\.stage_skills\.tests: unknown key \(did you mean test\?\)",
    ):
        loop_config.validate(
            {"workflow": {"stage_skills": {"tests": "property-testing"}}},
            ".agents/loop.yml",
            "repo",
        )


@pytest.mark.parametrize("stage", ["intent", "spec", "split", "plan", "build", "review", "land"])
def test_every_other_stage_takes_one_skill_name(stage: str) -> None:
    assert loop_config.validate({"workflow": {"stage_skills": {stage: "a-skill"}}}, "f", "repo")
    with pytest.raises(loop_config.ConfigError, match=rf"workflow\.stage_skills\.{stage}"):
        loop_config.validate({"workflow": {"stage_skills": {stage: ["a", "b"]}}}, "f", "repo")


# moved from the gatekeeper's PBT invariants (#4228) with `practice.test` (#4681)
_SKILL_NAME = st.from_regex(r"[a-z][a-z0-9-]{0,20}", fullmatch=True)


@given(value=st.one_of(_SKILL_NAME, st.lists(_SKILL_NAME, min_size=1, max_size=4)))
def test_loop_config_accepts_valid_stage_skills_test_values(value: str | list[str]) -> None:
    data = yaml.safe_load(yaml.safe_dump({"workflow": {"stage_skills": {"test": value}}}))
    assert (
        loop_config.validate(data, ".agents/loop.yml", "repo")["workflow"]["stage_skills"]["test"]
        == value
    )


@given(
    bad=st.one_of(
        st.booleans(),
        st.integers(),
        st.dictionaries(st.text(min_size=1, max_size=5), st.text(max_size=5), max_size=2),
        st.sampled_from(["", "   ", "\t"]),
        st.just([]),
        st.lists(st.sampled_from(["", "  ", 42, True, None]), min_size=1, max_size=3),
    )
)
def test_loop_config_refuses_invalid_stage_skills_test_values(bad: object) -> None:
    """A null is no value here (a bare key sets nothing in a loop.yml), unlike in the policy file, so it is not one."""
    data = yaml.safe_load(yaml.safe_dump({"workflow": {"stage_skills": {"test": bad}}}))
    with pytest.raises(loop_config.ConfigError, match=r"workflow\.stage_skills\.test"):
        loop_config.validate(data, ".agents/loop.yml", "repo")


@given(
    unknown=st.from_regex(r"[a-z][a-z0-9_]{1,12}", fullmatch=True).filter(
        lambda k: k not in loop_config.STAGES
    )
)
def test_loop_config_refuses_unknown_stages(unknown: str) -> None:
    data = {"workflow": {"stage_skills": {unknown: "custom-skill"}}}
    with pytest.raises(loop_config.ConfigError, match=unknown):
        loop_config.validate(data, ".agents/loop.yml", "repo")


def test_check_refuses_practice_in_the_policy_naming_its_new_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = repo_with(
        tmp_path, monkeypatch, {".gatekeeper.yml": "practice:\n  test: property-testing\n"}
    )
    code, said = run_check(repo, capsys)
    assert code == 1
    assert "practice: moved to .agents/loop.yml's `workflow.stage_skills` (#4681)" in said
    # a read of the base's copy (not strict) lets it through, as it does any section this pack does not know
    assert loop_config.validate_gatekeeper(
        {"practice": {"test": "x"}}, ".gatekeeper.yml", strict=False
    )


def test_workflow_is_an_operational_section_the_policy_file_refuses() -> None:
    with pytest.raises(loop_config.ConfigError, match="workflow is an operational key"):
        loop_config.validate_gatekeeper({"workflow": {"stage_skills": {}}}, ".gatekeeper.yml")


@pytest.mark.parametrize(
    "workflow",
    [
        # No PBT override on PR CI (default `pr` profile)
        """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest
""",
        # Explicit deterministic `pr` profile on PR CI
        """name: ci
on: [pull_request, merge_group]
jobs:
  test:
    runs-on: ubuntu-latest
    env:
      HYPOTHESIS_PROFILE: pr
    steps:
      - run: uv run pytest --hypothesis-profile=pr
""",
        # Nightly workflow (schedule only) may run non-deterministic nightly profile
        """name: nightly
on:
  schedule:
    - cron: '0 3 * * *'
jobs:
  deep-pbt:
    runs-on: ubuntu-latest
    env:
      HYPOTHESIS_PROFILE: nightly
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
""",
        # Shared workflow gating nightly job on schedule event
        """name: ci
on:
  pull_request: {}
  schedule:
    - cron: '0 3 * * *'
jobs:
  pr-test:
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest
  nightly-test:
    if: github.event_name == 'schedule'
    runs-on: ubuntu-latest
    steps:
      - run: PBT_PROFILE=nightly uv run pytest --hypothesis-profile=nightly
""",
        # Step-level schedule-only guard
        """name: ci
on:
  pull_request: {}
  schedule:
    - cron: '0 3 * * *'
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest
      - if: github.event_name == 'schedule'
        run: uv run pytest --hypothesis-profile=nightly
""",
        # Event-selected GitHub Actions expression resolving to `pr` on PRs (F2)
        """name: ci
on: [pull_request, schedule]
jobs:
  test:
    runs-on: ubuntu-latest
    env:
      HYPOTHESIS_PROFILE: ${{ github.event_name == 'schedule' && 'nightly' || 'pr' }}
    steps:
      - run: uv run pytest
""",
        # Event-selected expression with `pull_request` branch first (F2)
        """name: ci
on: [pull_request, schedule]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - env:
          HYPOTHESIS_PROFILE: ${{ github.event_name == 'pull_request' && 'pr' || 'nightly' }}
        run: uv run pytest
""",
        # Dynamic shell variable in run (F2)
        """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: HYPOTHESIS_PROFILE=$PROFILE uv run pytest
""",
        # Workflow-level nightly overridden by job-level `pr` (F4)
        """name: ci
on: pull_request
env:
  HYPOTHESIS_PROFILE: nightly
jobs:
  test:
    runs-on: ubuntu-latest
    env:
      HYPOTHESIS_PROFILE: pr
    steps:
      - run: uv run pytest
""",
        # Compound non-PR guards (G1)
        """name: ci
on: [pull_request, schedule, workflow_dispatch]
jobs:
  nightly-or:
    if: github.event_name == 'schedule' || github.event_name == 'workflow_dispatch'
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
  nightly-and:
    if: ${{ github.event_name == 'schedule' && github.repository == 'o/r' }}
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
  nightly-cron:
    if: github.event.schedule == '0 3 * * *'
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
""",
        # != 'pull_request' on [push, pull_request] without merge_group (G1 sibling)
        """name: ci
on: [push, pull_request]
jobs:
  push-only:
    if: github.event_name != 'pull_request'
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
""",
        # Inline event-selected expression in run: (G3)
        """name: ci
on: [pull_request, schedule]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=${{ github.event_name == 'schedule' && 'nightly' || 'pr' }}
      - run: HYPOTHESIS_PROFILE=${{ github.event_name == 'schedule' && 'nightly' || 'pr' }} uv run pytest
""",
        # Parenthesized guards, reversed operands, inputs/!schedule ternaries, matrix pr, and step-scoped event narrowing (H1/H3/H4/H6)
        """name: ci
on: [pull_request, merge_group, schedule]
jobs:
  paren-guards:
    if: github.event_name == 'schedule' && (github.repository == 'a/b' || github.repository == 'c/d')
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
  paren-right:
    if: (github.ref == 'x' || github.ref == 'y') && github.event_name == 'schedule'
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
  reversed-cmp:
    if: "'schedule' == github.event_name"
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
  pr-safe-exprs:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        profile: [pr]
    env:
      HYPOTHESIS_PROFILE: ${{ matrix.profile }}
    steps:
      - env:
          PBT_PROFILE: ${{ inputs.deep && 'nightly' || 'pr' }}
          FC_PROFILE: ${{ !github.event.schedule && 'pr' || 'nightly' }}
        run: uv run pytest
  step-narrowed-by-job:
    if: github.event_name == 'pull_request'
    runs-on: ubuntu-latest
    steps:
      - if: github.event_name == 'merge_group'
        run: uv run pytest --hypothesis-profile=nightly
""",
    ],
)
def test_check_passes_with_deterministic_pr_ci(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    workflow: str,
) -> None:
    repo = repo_with(
        tmp_path,
        monkeypatch,
        {
            ".agents/loop.yml": stage_skills_yml("    test: [tdd, property-testing]\n"),
            ".github/workflows/ci.yml": workflow,
        },
    )
    code, said = run_check(repo, capsys)
    assert code == 0, said


@pytest.mark.parametrize(
    "workflow, expected_token",
    [
        (
            """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
""",
            "--hypothesis-profile=nightly",
        ),
        (
            """name: ci
on:
  pull_request: {}
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-seed=random
""",
            "--hypothesis-seed=random",
        ),
        (
            """name: ci
on: [push, merge_group]
env:
  HYPOTHESIS_PROFILE: verify
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest
""",
            "HYPOTHESIS_PROFILE=verify",
        ),
        (
            """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: PBT_PROFILE=nightly npm test
""",
            "PBT_PROFILE=nightly",
        ),
        # Quoted CLI flags and env assignments (F1)
        (
            """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: HYPOTHESIS_PROFILE="nightly" uv run pytest
""",
            "HYPOTHESIS_PROFILE=nightly",
        ),
        (
            """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: export HYPOTHESIS_PROFILE='nightly' && uv run pytest
""",
            "HYPOTHESIS_PROFILE=nightly",
        ),
        (
            """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile='nightly'
""",
            "--hypothesis-profile=nightly",
        ),
        (
            """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile "verify"
""",
            "--hypothesis-profile=verify",
        ),
        (
            """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-seed="random"
""",
            "--hypothesis-seed=random",
        ),
        # Non-narrowing `if:` still running on merge_group or pull_request (F3)
        (
            """name: ci
on: [pull_request, merge_group]
jobs:
  test:
    if: github.event_name != 'pull_request'
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
""",
            "--hypothesis-profile=nightly",
        ),
        (
            """name: ci
on: [push, pull_request]
jobs:
  test:
    if: github.event_name == 'push' || github.event_name == 'pull_request'
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
""",
            "--hypothesis-profile=nightly",
        ),
        # Job-level env, step-level env, and pull_request_target (F5)
        (
            """name: ci
on: pull_request_target
jobs:
  test:
    runs-on: ubuntu-latest
    env:
      HYPOTHESIS_PROFILE: nightly
    steps:
      - run: uv run pytest
""",
            "HYPOTHESIS_PROFILE=nightly",
        ),
        (
            """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - env:
          PBT_PROFILE: nightly
        run: npm test
""",
            "PBT_PROFILE=nightly",
        ),
        # Expressions containing 'pr' that evaluate to 'nightly' on PR or merge_group (G2)
        (
            """name: ci
on: [pull_request, merge_group]
jobs:
  test:
    runs-on: ubuntu-latest
    env:
      HYPOTHESIS_PROFILE: ${{ github.event_name != 'pull_request' && 'nightly' || 'pr' }}
    steps:
      - run: uv run pytest
""",
            "HYPOTHESIS_PROFILE=nightly",
        ),
        (
            """name: ci
on: [pull_request, schedule]
jobs:
  test:
    runs-on: ubuntu-latest
    env:
      HYPOTHESIS_PROFILE: ${{ github.event_name == 'pull_request' && 'nightly' || 'pr' }}
    steps:
      - run: uv run pytest
""",
            "HYPOTHESIS_PROFILE=nightly",
        ),
        (
            """name: ci
on: [pull_request, merge_group]
jobs:
  test:
    runs-on: ubuntu-latest
    env:
      HYPOTHESIS_PROFILE: ${{ github.event_name == 'pull_request' && 'pr' || 'nightly' }}
    steps:
      - run: uv run pytest
""",
            "HYPOTHESIS_PROFILE=nightly",
        ),
        # Non-PR branch OR'd with unknown condition still runs on PR (G4)
        (
            """name: ci
on: [pull_request, push]
jobs:
  test:
    if: always() || github.event_name == 'push'
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
""",
            "--hypothesis-profile=nightly",
        ),
        # Non-ternary expressions resolving to nightly on PR (H1)
        (
            """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        profile: [nightly]
    env:
      HYPOTHESIS_PROFILE: ${{ matrix.profile }}
    steps:
      - run: uv run pytest
""",
            "HYPOTHESIS_PROFILE=nightly",
        ),
        (
            """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    env:
      HYPOTHESIS_PROFILE: ${{ github.event_name != 'schedule' && 'nightly' || '' }}
    steps:
      - run: uv run pytest
""",
            "HYPOTHESIS_PROFILE=nightly",
        ),
        (
            """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    env:
      HYPOTHESIS_PROFILE: ${{ github.event_name != 'schedule' && 'nightly' }}
    steps:
      - run: uv run pytest
""",
            "HYPOTHESIS_PROFILE=nightly",
        ),
        (
            """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    env:
      HYPOTHESIS_PROFILE: ${{ 'nightly' }}
    steps:
      - run: uv run pytest
""",
            "HYPOTHESIS_PROFILE=nightly",
        ),
        # Negated / empty schedule guards still run on PRs (H2)
        (
            """name: ci
on: [pull_request, schedule]
jobs:
  test:
    if: github.event.schedule != '0 3 * * *'
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
""",
            "--hypothesis-profile=nightly",
        ),
        (
            """name: ci
on: [pull_request, schedule]
jobs:
  test:
    if: ${{ !github.event.schedule }}
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
""",
            "--hypothesis-profile=nightly",
        ),
        (
            """name: ci
on: [pull_request, schedule]
jobs:
  test:
    if: github.event.schedule == ''
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
""",
            "--hypothesis-profile=nightly",
        ),
        (
            """name: ci
on: [pull_request, schedule]
jobs:
  test:
    if: ${{ !(github.event_name == 'schedule') }}
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
""",
            "--hypothesis-profile=nightly",
        ),
        # Unknown / falsy ternary conditions picking nightly on PR (H3)
        (
            """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    env:
      HYPOTHESIS_PROFILE: ${{ github.ref == 'refs/heads/main' && 'pr' || 'nightly' }}
    steps:
      - run: uv run pytest
""",
            "HYPOTHESIS_PROFILE=nightly",
        ),
        (
            """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    env:
      HYPOTHESIS_PROFILE: ${{ inputs.quick && 'pr' || 'nightly' }}
    steps:
      - run: uv run pytest
""",
            "HYPOTHESIS_PROFILE=nightly",
        ),
        # Quoted inline expressions in run: (H5)
        (
            """name: ci
on: [pull_request, schedule]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile="${{ github.event_name != 'schedule' && 'nightly' || 'pr' }}"
""",
            "--hypothesis-profile=nightly",
        ),
        (
            """name: ci
on: [pull_request, schedule]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: HYPOTHESIS_PROFILE="${{ github.event_name != 'schedule' && 'nightly' || 'pr' }}" uv run pytest
""",
            "HYPOTHESIS_PROFILE=nightly",
        ),
    ],
)
def test_check_reports_non_deterministic_pr_ci_pbt_profile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    workflow: str,
    expected_token: str,
) -> None:
    repo = repo_with(
        tmp_path,
        monkeypatch,
        {
            ".agents/loop.yml": stage_skills_yml("    test: property-testing\n"),
            ".github/workflows/ci.yml": workflow,
        },
    )
    code, said = run_check(repo, capsys)
    assert code == 1
    assert expected_token in said
    assert ".github/workflows/ci.yml" in said


@pytest.mark.parametrize(
    "skills_yaml", ["", stage_skills_yml("    test: none\n"), stage_skills_yml("    test: tdd\n")]
)
def test_check_skips_pbt_ci_check_when_pbt_not_configured(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    skills_yaml: str,
) -> None:
    workflow = """name: ci
on: pull_request
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: uv run pytest --hypothesis-profile=nightly
"""
    files = {".github/workflows/ci.yml": workflow}
    if skills_yaml:
        files[".agents/loop.yml"] = skills_yaml
    repo = repo_with(tmp_path, monkeypatch, files)
    code, said = run_check(repo, capsys)
    assert code == 0, said


@pytest.mark.parametrize("skill", ["pbt", "vendor/pbt", "My-Property-Checks"])
def test_a_developer_s_own_test_skill_turns_the_contract_on_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], skill: str
) -> None:
    """The highest layer that names a test skill wins: a setup file's PBT skill holds the repo's PR CI to it. A PBT
    skill is one named `pbt`, ending `/pbt`, or holding `property`, in any case."""
    workflow = (
        "on: pull_request\njobs:\n  t:\n    steps:\n      - run: pytest --hypothesis-seed=random\n"
    )
    repo = repo_with(tmp_path, monkeypatch, {".github/workflows/ci.yml": workflow})
    (Path(os.environ["HOME"]) / ".agents").mkdir()
    (Path(os.environ["HOME"]) / ".agents" / "loop.yml").write_text(
        stage_skills_yml(f"    test: {skill}\n")
    )
    code, said = run_check(repo, capsys)
    assert code == 1 and "--hypothesis-seed=random" in said


def test_stage_skills_takes_each_stage_from_the_highest_layer_naming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A checkout's file swaps one stage's skill and keeps the repo's others; a stage it lists bare sets nothing, so
    it never hides the repo's skill."""
    repo = repo_with(
        tmp_path,
        monkeypatch,
        {
            ".agents/loop.yml": stage_skills_yml("    plan: writing-plans\n    test: tdd\n"),
            ".agents/loop.local.yml": stage_skills_yml("    test: property-testing\n    plan:\n"),
        },
    )
    config = loop_config.load_config(repo)
    assert loop_config.stage_skills(config) == {"plan": "writing-plans", "test": "property-testing"}
    assert loop_config.stage_skills(loop_config.load_config(None)) == {}


def test_the_check_runs_as_pre_commit_and_the_lint_task_run_it(tmp_path: Path) -> None:
    """End to end through the command pre-commit's and `lint:loop-config`'s hook runs, uv and the script's header."""
    repo, home = tmp_path / "repo", tmp_path / "home"
    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / ".agents").mkdir()
    home.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    (repo / ".agents" / "loop.yml").write_text(stage_skills_yml("    test: property-testing\n"))
    workflow = repo / ".github" / "workflows" / "ci.yml"
    workflow.write_text(
        "on: pull_request\njobs:\n  t:\n    steps:\n      - run: pytest --hypothesis-profile=pr\n"
    )
    env = {**os.environ, "HOME": str(home)}

    def check() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["uv", "run", "-q", "--script", str(SCRIPT), "check"],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    passed = check()
    assert passed.returncode == 0, passed.stderr
    workflow.write_text(workflow.read_text().replace("profile=pr", "profile=nightly"))
    failed = check()
    assert failed.returncode == 1
    assert (
        ".github/workflows/ci.yml" in failed.stderr
        and "--hypothesis-profile=nightly" in failed.stderr
    )
