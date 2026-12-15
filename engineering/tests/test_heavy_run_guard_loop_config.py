"""The heavy-run hook reads `cloud.worker` from the loop config (#4039): the highest layer of `.agents/loop.local.yml`,
`.agents/loop.yml` and the setup's `~/.agents` files that sets it decides; only `none` keeps a heavy run on the host.
With PyYAML the hook reads the file as YAML; without it, its own reader of the two forms a person writes agrees with
YAML where it answers, and a file it can't read for sure is cloud-routed (fails closed)."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "gatekeeper-hooks" / "hooks" / "heavy_run_guard.py"


def load(name: str, path: Path) -> object:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


guard = load("heavy_run_guard_4039", HOOK)

CASES = [
    # (.agents/loop.yml, whether the hook keeps the run on the host)
    ("cloud:\n  worker: none\n", True),
    ("cloud:\n  worker: none  # the suite needs a device\n", True),
    ('cloud:\n  worker: "none"\n', True),
    ("cloud:\n  worker: None\n", True),
    ("cloud: {worker: none}\n", True),
    ("cloud: {env: x, worker: none}\n", True),
    ("backend: omnigent\ncloud:\n  env: agent-skills-dev\n  worker: none\n", True),
    ("cloud:\n  # worker: claude-cloud\n  worker: none\n", True),
    ("cloud:\n  worker: claude-cloud\n  gate: test\n", False),
    ("cloud: {worker: claude-cloud}\n", False),
    ("cloud:\n  env: agent-skills-dev\n", False),  # unset: the default cloud worker
    ("agents:\n  lead: {autocompact: 200k}\n", False),
    ("", False),
    ("# worker: none\n", False),
    ("host:\n  worker: none\n", False),  # another section's key is no cloud.worker
    ("cloud:\n  envs:\n    acme/x:\n      worker: none\n", False),  # deeper than cloud's own keys
    ("cloud:\n  worker:\n    - none\n", False),  # not a name: cloud-routed
    ("cloud:\n  worker: [none\n", False),  # no YAML: cloud-routed
]


def repo_with(tmp_path: Path, text: str | None, local: str | None = None) -> Path:
    repo = tmp_path / "repo"
    (repo / ".agents").mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / ".gatekeeper.yml").write_text("checks:\n  gate: mise run check\n")
    if text is not None:
        (repo / ".agents" / "loop.yml").write_text(text)
    if local is not None:
        (repo / ".agents" / "loop.local.yml").write_text(local)
    return repo


@pytest.fixture(autouse=True)
def no_setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty home: the setup's ~/.agents files are a test's own."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(guard.Path, "home", classmethod(lambda cls: home))
    return home


@pytest.mark.parametrize(("text", "hook"), CASES)
def test_cloud_worker_none_alone_keeps_a_heavy_run_on_the_host(
    tmp_path: Path, text: str, hook: bool
) -> None:
    repo = repo_with(tmp_path, text)
    assert (guard.loop_repo(repo) is None) == hook


@pytest.mark.parametrize(("text", "hook"), CASES)
def test_the_stdlib_reader_agrees_with_yaml_or_fails_closed(text: str, hook: bool) -> None:
    by_line = guard._worker_by_line(text)
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        data = None
    cloud = data.get("cloud") if isinstance(data, dict) else None
    by_yaml = cloud.get("worker") if isinstance(cloud, dict) else None
    if by_line is guard.UNREAD:
        return  # cloud-routed: never looser than YAML
    said_none = isinstance(by_line, str) and by_line.lower() == "none"
    assert said_none == (isinstance(by_yaml, str) and by_yaml.lower() == "none")
    assert not said_none or hook


def test_a_repo_without_gatekeeper_yml_is_no_loop_repo(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, "cloud:\n  worker: claude-cloud\n")
    assert guard.loop_repo(repo) == repo
    (repo / ".gatekeeper.yml").unlink()
    assert guard.loop_repo(repo) is None and guard.gated_repo(repo) is None


def test_the_checkout_layer_beats_the_repo_and_the_setup_layers(
    tmp_path: Path, no_setup: Path
) -> None:
    repo = repo_with(tmp_path, "cloud:\n  worker: claude-cloud\n", local="cloud:\n  worker: none\n")
    assert guard.loop_repo(repo) is None
    (repo / ".agents" / "loop.local.yml").unlink()
    assert guard.loop_repo(repo) == repo
    (repo / ".agents" / "loop.yml").write_text("backend: omnigent\n")  # the repo sets no worker
    (no_setup / ".agents").mkdir()
    (no_setup / ".agents" / "loop.yml").write_text("cloud:\n  worker: none\n")
    assert guard.loop_repo(repo) is None  # the setup's says host workers
    (no_setup / ".agents" / "loop.local.yml").write_text("cloud:\n  worker: claude-cloud\n")
    assert guard.loop_repo(repo) == repo  # this machine's beats the setup's


def test_without_pyyaml_the_hook_reads_the_line_form(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "yaml", None)  # an import of it fails, as in a bare python3
    assert guard.loop_repo(repo_with(tmp_path, "cloud:\n  worker: none\n")) is None
    assert guard.loop_repo(repo_with(tmp_path, "cloud:\n  worker: [none\n")) is not None


def test_the_hook_process_reads_the_loop_config_in_a_restricted_environment(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, "cloud:\n  worker: claude-cloud\n")
    call = {"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": "pytest -q"}}
    env = {
        "PATH": "/usr/bin:/bin",
        "RUNNER_SERVER_URL": "http://127.0.0.1:1",
        "HOME": str(tmp_path / "home"),
    }

    def run() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(HOOK)],
            input=json.dumps(call),
            capture_output=True,
            text=True,
            cwd=repo,
            env=env,
            check=False,
        )

    assert run().returncode == 2  # cloud workers: the heavy run is refused on the host
    (repo / ".agents" / "loop.yml").write_text("cloud:\n  worker: none\n")
    assert run().returncode == 0


# --- loop.ignore_branches (#4240): the loop's own guards stand down on a branch the loop config names ---------------

from engineering.tests.test_push_guard_scope import (  # noqa: F401  (fixtures pytest finds by name)
    COMMANDS,
    HOLD,
    MERGE,
    OPEN_INTO_MAIN,
    WRAPPERS,
    bare_template,
    claude,
    forge,
    isolated_git,
    merged,
    merged_templates,
    pc,
    row,
    run_hook,
)

common = sys.modules[
    "_guard_common"
]  # the shared reader heavy_run_guard and push_merge_guard both import
IGNORE = "loop:\n  ignore_branches:\n    - spike/*\n    - project/*\n"
IGNORE_CASES = [
    # (a loop.yml, whether `spike/try` is ignored)
    (IGNORE, True),
    ("loop:\n  ignore_branches: [spike/*]\n", True),
    ('loop:\n  ignore_branches: ["spike/*", project/*]\n', True),
    ("loop: {ignore_branches: [spike/*]}\n", True),
    ("loop:\n  ignore_branches:\n  - spike/*  # spikes\n", True),
    (
        "cloud:\n  worker: claude-cloud\nloop:\n  # mine\n  ignore_branches:\n    - 'spike/*'\n",
        True,
    ),
    ("loop:\n  ignore_branches: [project/*]\n", False),
    ("loop:\n  ignore_branches: []\n", False),
    ("loop:\n  ignore_branches:\n", False),
    ("loop: {}\n", False),
    ("cloud:\n  ignore_branches: [spike/*]\n", False),  # another section's key
    ("loop:\n  agents:\n    ignore_branches: [spike/*]\n", False),  # deeper than loop's own keys
    ("loop:\n  ignore_branches: spike/*\n", False),  # not a list: unread, so guarded
    ("loop:\n  ignore_branches: [spike/*\n", False),  # no YAML: unread, so guarded
    ("loop:\n  ignore_branches: [true]\n", False),  # not a name
    ("loop: [spike/*]\n", False),
    ("loop: {ignore_branches: spike/*}\n", False),  # not a list
    (
        "loop:\n  ignore_branches: [spike/*, true]\n",
        False,
    ),  # one item no name: the whole list unread
    ("", False),
]


def on_branch(repo: Path, branch: str) -> None:
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", branch], check=True)


@pytest.mark.parametrize(("text", "ignored"), IGNORE_CASES)
def test_ignore_branches_lets_a_heavy_run_through_on_a_named_branch_alone(
    tmp_path: Path, text: str, ignored: bool
) -> None:
    repo = repo_with(tmp_path, "cloud:\n  worker: claude-cloud\n", local=text)
    assert guard.loop_repo(repo) == repo  # on the default branch: guarded
    on_branch(repo, "spike/try")
    assert (guard.loop_repo(repo) is None) == ignored


@pytest.mark.parametrize(("text", "ignored"), IGNORE_CASES)
def test_without_pyyaml_the_ignore_list_is_read_the_same_or_guarded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str, ignored: bool
) -> None:
    monkeypatch.setitem(sys.modules, "yaml", None)  # an import of it fails, as in a bare python3
    repo = repo_with(tmp_path, "cloud:\n  worker: claude-cloud\n", local=text)
    on_branch(repo, "spike/try")
    assert (guard.loop_repo(repo) is None) == ignored


# texts YAML reads one way and the line reader leaves to it (UNREAD): a key set twice, which YAML keeps the last of
AGREEMENT_ONLY = [
    ("loop:\n  ignore_branches: [x]\nloop:\n  ignore_branches: [spike/*]\n", None),
    ("loop:\n  ignore_branches: [a: b]\n", None),
    ("loop:\n  ignore_branches:\n    - *alias\n", None),
    ("loop:\n  ignore_branches:\n    - x\n    -\n", None),
]


@pytest.mark.parametrize(("text", "ignored"), IGNORE_CASES + AGREEMENT_ONLY)
def test_the_stdlib_ignore_reader_agrees_with_yaml_or_reads_nothing(
    text: str, ignored: bool | None
) -> None:
    by_line = common._ignore_branches_by_line(text)
    by_yaml = common.ignore_branches_of(text, yaml.safe_load)
    if (
        by_yaml is common.UNREAD
    ):  # what YAML can't take as a list of names, the line reader takes as nothing either
        assert by_line is common.UNREAD, text
    if by_line is common.UNREAD:
        return  # guarded: never looser than YAML
    assert by_line == (by_yaml if by_yaml is not common.UNREAD else by_line)
    assert by_yaml is not common.UNREAD or by_line in (None, []), text


def test_the_highest_layer_that_sets_the_list_wins(tmp_path: Path, no_setup: Path) -> None:
    repo = repo_with(tmp_path, "cloud:\n  worker: claude-cloud\n")
    on_branch(repo, "spike/try")
    (no_setup / ".agents").mkdir()
    (no_setup / ".agents" / "loop.yml").write_text(IGNORE)  # the setup's
    assert guard.loop_repo(repo) is None
    (no_setup / ".agents" / "loop.local.yml").write_text(
        "loop:\n  ignore_branches: []\n"
    )  # this machine clears it
    assert guard.loop_repo(repo) == repo
    (repo / ".agents" / "loop.yml").write_text(
        "cloud:\n  worker: claude-cloud\n" + IGNORE
    )  # the repo's
    assert guard.loop_repo(repo) is None
    (repo / ".agents" / "loop.local.yml").write_text(
        "loop:\n  ignore_branches: [project/*]\n"
    )  # this checkout's
    assert guard.loop_repo(repo) == repo
    for unread in (
        "loop:\n  ignore_branches: [spike/*\n",
        "loop: [spike/*]\n",
        "loop:\n  ignore_branches: x\n",
    ):
        (repo / ".agents" / "loop.local.yml").write_text(
            unread
        )  # unreadable: guarded, never a lower layer's
        assert guard.loop_repo(repo) == repo, unread


def test_without_pyyaml_an_unreadable_higher_layer_still_keeps_the_guard_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "yaml", None)
    repo = repo_with(tmp_path, "cloud:\n  worker: claude-cloud\n" + IGNORE)
    on_branch(repo, "spike/try")
    assert guard.loop_repo(repo) is None
    for unread in (
        "loop:\n  ignore_branches: spike/*\n",
        "loop: {ignore_branches: spike/*}\n",
        "loop: [x]\n",
    ):
        (repo / ".agents" / "loop.local.yml").write_text(unread)
        assert guard.loop_repo(repo) == repo, unread


def test_a_detached_head_and_a_non_ignored_branch_stay_guarded(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, "cloud:\n  worker: claude-cloud\n" + IGNORE)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.email=l@e",
            "-c",
            "user.name=l",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "c",
        ],
        check=True,
    )
    on_branch(repo, "feature/x")
    assert guard.loop_repo(repo) == repo
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "--detach"], check=True)
    assert common.head_branch(repo) is None and guard.loop_repo(repo) == repo
    (repo / ".agents" / "loop.local.yml").write_text("loop:\n  ignore_branches: ['*']\n")
    assert (
        guard.loop_repo(repo) == repo
    )  # even a glob that names every branch names no detached HEAD
    (repo / ".agents" / "loop.local.yml").unlink()
    on_branch(repo, "project/acme")
    assert guard.loop_repo(repo) is None


def test_a_linked_worktree_is_judged_by_its_own_branch(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, "cloud:\n  worker: claude-cloud\n" + IGNORE)
    run = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)
    run("-c", "user.email=l@e", "-c", "user.name=l", "commit", "-q", "--allow-empty", "-m", "c")
    wt = tmp_path / "wt"
    run("worktree", "add", "-q", "-b", "spike/try", str(wt))
    (wt / ".gatekeeper.yml").write_text("checks:\n  gate: mise run check\n")
    (wt / ".agents").mkdir(exist_ok=True)
    (wt / ".agents" / "loop.yml").write_text("cloud:\n  worker: claude-cloud\n" + IGNORE)
    assert common.head_branch(wt) == "spike/try"
    assert guard.loop_repo(wt) is None  # the worktree's branch is ignored
    assert guard.loop_repo(repo) == repo  # its main checkout's branch is not


def test_the_hook_as_claude_code_runs_it_lets_an_ignored_branchs_heavy_run_through(
    tmp_path: Path,
) -> None:
    """Through the command hooks-claude.json gives Claude Code, in a process with its own HOME."""
    repo = repo_with(tmp_path, "cloud:\n  worker: claude-cloud\n" + IGNORE)
    [command] = [c for name, c in COMMANDS.items() if name == "heavy_run_guard.py"]

    def run(cmd: str) -> int:
        payload = json.dumps(
            {"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": cmd}}
        )
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(tmp_path / "home"),
            "RUNNER_SERVER_URL": "http://127.0.0.1:1",
            "CLAUDE_PLUGIN_ROOT": str(WRAPPERS.parent),
        }
        return subprocess.run(
            ["sh", "-c", command],
            input=payload,
            text=True,
            capture_output=True,
            env=env,
            check=False,
        ).returncode

    assert run("pytest -q") == 2 and run("sleep 60") == 2  # the default branch: guarded
    on_branch(repo, "spike/try")
    assert run("pytest -q") == 0 and run("sleep 60") == 0


def ignore_in(where: Path, globs: str = "[pr]") -> None:
    """`loop.ignore_branches` in the checkout's repo layer, naming the fixture's PR branch `pr`."""
    (where / ".agents").mkdir(exist_ok=True)
    (where / ".agents" / "loop.yml").write_text(f"loop:\n  ignore_branches: {globs}\n")


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_the_merge_guard_skips_an_ignored_branch_without_asking_the_forge(merged, forge, tmp_path):  # noqa: F811
    env = {**forge.env, "HOME": str(tmp_path / "home")}
    forge.set(pulls=OPEN_INTO_MAIN)
    assert run_hook(MERGE, merged, row(merged), env=env)[0] == 1  # an open PR into main: refused
    ignore_in(merged)
    forge.set(pulls=OPEN_INTO_MAIN)
    assert run_hook(MERGE, merged, row(merged), env=env) == (0, "")
    assert forge.asked() == ""  # an ignored branch is never looked up
    code, err = claude("git push origin pr", merged, dict(env))
    assert (code, err) == (0, "") and forge.asked() == ""
    ignore_in(merged, "[spike/*]")  # another branch's glob: guarded again
    assert run_hook(MERGE, merged, row(merged), env=env)[0] == 1
    assert claude("git push origin pr", merged, dict(env))[0] == 2
    ignore_in(merged, "[pr")  # unreadable: guarded
    assert run_hook(MERGE, merged, row(merged), env=env)[0] == 1


# pre-commit installs and real pushes take a second or more each: slow, run by acceptance/4240 and `mise run test-slow`
@pytest.mark.slow
def test_pre_commit_lets_an_ignored_branch_push(pc, merged, forge, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    forge.set(pulls=OPEN_INTO_MAIN)
    code, out = pc()
    assert code != 0 and "push_merge_guard: refused" in out
    ignore_in(merged)
    forge.set(pulls=OPEN_INTO_MAIN)
    assert pc()[0] == 0


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_ignore_branches_leaves_a_hold_and_the_secret_guard_in_force(merged, forge, tmp_path):  # noqa: F811
    """A hold is the owner's stop and a secret's leak no branch's business: neither guard reads the ignore list."""
    env = {**forge.env, "HOME": str(tmp_path / "home")}
    ignore_in(merged)
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    code, err = run_hook(HOLD, merged, row(merged), env=env)
    assert code == 1 and "loop:hold" in err
    payload = json.dumps(
        {"tool_name": "Bash", "cwd": str(merged), "tool_input": {"command": "env"}}
    )
    done = subprocess.run(
        ["sh", "-c", COMMANDS["secret_env_guard.py"]],
        input=payload,
        capture_output=True,
        text=True,
        env={**os.environ, **env, "CLAUDE_PLUGIN_ROOT": str(WRAPPERS.parent)},
        check=False,
    )
    assert done.returncode == 2 and "secret_env_guard" in done.stderr


def test_with_pyyaml_the_hook_reads_what_only_yaml_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A list split over lines is a list to YAML: the hook reads it with PyYAML where it is installed, and without it
    leaves it unread (guarded), never looser."""
    split = "loop:\n  ignore_branches: [\n    spike/*,\n  ]\n"
    repo = repo_with(tmp_path, "cloud:\n  worker: claude-cloud\n", local=split)
    on_branch(repo, "spike/try")
    assert guard.loop_repo(repo) is None
    monkeypatch.setitem(sys.modules, "yaml", None)
    assert guard.loop_repo(repo) == repo
