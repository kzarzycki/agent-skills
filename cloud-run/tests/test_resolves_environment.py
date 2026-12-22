"""``claude_cloud.py`` resolves the environment of a checkout with no pin of its own, on real ``git worktree add``
worktrees: its main checkout's pin, then the account's environment by name (#4986)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from test_claude_cloud import World, cc, git, make_repo, no_wait, pin_of, world  # noqa: F401

PIN = ".claude/settings.local.json"
DEFINITION = ".claude/claude-cloud-environment.json"


class Runner:
    """The injected runner: git is real, `gh` and `claude` are stubs, and each `claude --cloud` start is kept with
    the pin its checkout held at that moment."""

    def __init__(self) -> None:
        self.started: list[str] = []

    def __call__(self, *cmd: str, check: bool = True, **kw: Any) -> subprocess.CompletedProcess:
        if cmd[0] == "gh":
            return subprocess.CompletedProcess(cmd, 0, "ana\n", "")
        if cmd[0] != "script":
            return cc._run(*cmd, check=check, **kw)
        root = Path(kw["cwd"])
        self.started.append(cc.pinned(root))
        ref = next(w for w in " ".join(cmd).split() if w.startswith("claude-cloud-run/")).strip(".")
        commit = git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "exit 3", cwd=root)
        git("push", "-q", "origin", f"{commit}:refs/heads/{ref}", cwd=root)
        return subprocess.CompletedProcess(cmd, 0, "https://claude.ai/code/session_01A\n", "")


@pytest.fixture
def tree(tmp_path: Path, world: World) -> Path:  # noqa: F811
    """A fresh worktree, its branch pushed, of a repo whose committed definition names `widget-dev`."""
    return worktree(make_repo(tmp_path, {"name": "widget-dev"}), tmp_path / "wt")


def worktree(repo: Path, at: Path) -> Path:
    git("worktree", "add", "-q", "-b", "feature", str(at), cwd=repo)
    git("push", "-q", "origin", "feature", cwd=at)
    return at


def env(name: str) -> dict:
    return {"name": name, "description": "", "config": {}}


def pin(root: Path, value: str) -> None:
    (root / ".claude").mkdir(exist_ok=True)
    (root / PIN).write_text(json.dumps({"remote": {"defaultEnvironmentId": value}}))


def run(root: Path, runner: Runner) -> int:
    return cc.run_command("mise run check", path=str(root), run=runner, **no_wait())


def test_run_resolves_environment_from_the_main_checkouts_pin_and_writes_it(
    tree: Path,
    tmp_path: Path,
    world: World,  # noqa: F811
) -> None:
    pin(tmp_path / "co", "env_main")
    world.envs["env_dev"] = env("widget-dev")
    (tree / PIN).write_text('{"model": "x", "remote": {"a": 1}}')
    runner = Runner()
    assert run(tree, runner) == 3
    assert runner.started == ["env_main"]
    kept = {"model": "x", "remote": {"a": 1, "defaultEnvironmentId": "env_main"}}
    assert json.loads((tree / PIN).read_text()) == kept
    assert world.requests == []  # a pin asks the account nothing
    # the checkout's own pin wins over the main checkout's
    pin(tree, "env_own")
    assert run(tree, runner) == 3
    assert runner.started[-1] == pin_of(tree) == "env_own"


def test_run_resolves_environment_by_the_definitions_name_and_writes_it(
    tree: Path,
    tmp_path: Path,
    world: World,  # noqa: F811
) -> None:
    world.envs |= {
        "env_d": env("Default"),
        "env_repo": env("widget"),
        "env_dev": env("widget-dev"),
    }
    runner = Runner()
    assert run(tree, runner) == 3
    assert runner.started == ["env_dev"] and pin_of(tree) == "env_dev"
    assert not (tmp_path / "co" / PIN).exists()  # the main checkout is left as it was


@pytest.mark.parametrize("definition", [{}, None])
def test_run_resolves_environment_by_the_repositorys_name_when_the_definition_gives_none(
    tmp_path: Path,
    world: World,  # noqa: F811
    definition: dict | None,
) -> None:
    tree = worktree(make_repo(tmp_path, definition), tmp_path / "wt")
    world.envs |= {"env_d": env("Default"), "env_repo": env("widget")}
    runner = Runner()
    assert run(tree, runner) == 3
    assert runner.started == ["env_repo"]


def test_start_resolves_environment_by_the_definitions_name(
    tree: Path,
    world: World,  # noqa: F811
) -> None:
    world.envs |= {"env_repo": env("widget"), "env_dev": env("widget-dev")}

    def fake(*cmd: str, **_k: Any) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(cmd, 0, "https://claude.ai/code/session_01A\n", "")

    assert cc.start_session("x", tree, "feature", fake, cc.Out()) == 0
    assert pin_of(tree) == "env_dev"


def test_check_resolves_environment_and_changes_nothing(
    tree: Path,
    tmp_path: Path,
    world: World,  # noqa: F811
    capfd: pytest.CaptureFixture[str],
) -> None:
    assert cc.check(str(tree)) == 1
    assert "claude_cloud.py setup" in capfd.readouterr().err
    world.envs["env_dev"] = env("widget-dev")
    assert cc.check(str(tree)) == 0
    assert "ok, environment env_dev (named 'widget-dev' on the account)" in capfd.readouterr().out
    pin(tmp_path / "co", "env_main")
    assert cc.check(str(tree / ".agents")) == 0  # from a subdirectory
    assert "environment env_main (pinned in the main checkout)" in capfd.readouterr().out
    assert not (tree / PIN).exists()


def refused(root: Path, capfd: pytest.CaptureFixture[str]) -> str:
    """What `run` prints when it exits 125 without starting a session or pinning, the host fallback included."""
    runner = Runner()
    before = (root / PIN).read_text() if (root / PIN).exists() else None
    assert run(root, runner) == 125
    assert runner.started == []
    assert ((root / PIN).read_text() if (root / PIN).exists() else None) == before
    err = capfd.readouterr().err
    assert "run it on this host instead: mise run check" in err
    return err


def test_run_that_resolves_environment_to_none_exits_125_naming_setup(
    tree: Path,
    world: World,  # noqa: F811
    capfd: pytest.CaptureFixture[str],
) -> None:
    world.envs |= {"env_d": env("Default"), "env_repo": env("widget")}
    err = refused(tree, capfd)
    assert "claude_cloud.py setup" in err and "none is named 'widget-dev'" in err


def test_run_that_resolves_environment_to_two_of_one_name_says_so(
    tree: Path,
    world: World,  # noqa: F811
    capfd: pytest.CaptureFixture[str],
) -> None:
    world.envs |= {"env_1": env("widget-dev"), "env_2": env("widget-dev")}
    err = refused(tree, capfd)
    assert "2 cloud environments are named 'widget-dev' (env_1, env_2)" in err


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (cc.Refused("no Claude Code login on this host"), "no Claude Code login on this host"),
        (KeyError("claudeAiOauth"), "could not be read (KeyError)"),
        (FileNotFoundError("claude"), "claude"),
    ],
)
def test_run_that_resolves_environment_without_a_login_names_the_cause(
    tree: Path,
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    error: Exception,
    said: str,
) -> None:
    def headers(*_a: Any, **_k: Any) -> dict:
        raise error

    monkeypatch.setattr(cc.ENVS, "headers", headers)
    err = refused(tree, capfd)
    assert said in err and cc.MISSING not in err


@pytest.mark.parametrize(
    ("text", "said"),
    [("{", "is not JSON"), ("[]", "must hold a JSON object"), ('{"name": "Default"}', "'Default'")],
)
def test_run_that_resolves_environment_from_a_bad_definition_names_the_cause(
    tree: Path,
    world: World,  # noqa: F811
    capfd: pytest.CaptureFixture[str],
    text: str,
    said: str,
) -> None:
    world.envs |= {"env_d": env("Default"), "env_repo": env("widget")}
    (tree / DEFINITION).write_text(text)
    git("commit", "-qam", "definition", cwd=tree)
    git("push", "-q", "origin", "feature", cwd=tree)
    err = refused(tree, capfd)
    assert said in err and DEFINITION in err


@pytest.mark.parametrize("text", ["{", "[]"])
def test_run_that_resolves_environment_never_overwrites_a_settings_file_it_cannot_read(
    tree: Path,
    world: World,  # noqa: F811
    capfd: pytest.CaptureFixture[str],
    text: str,
) -> None:
    world.envs["env_dev"] = env("widget-dev")
    (tree / PIN).write_text(text)
    assert "can't be pinned there" in refused(tree, capfd)


def test_run_resolves_environment_of_a_bare_repos_worktree_by_name_never_by_a_pin_beside_it(
    tmp_path: Path,
    world: World,  # noqa: F811
) -> None:
    root = make_repo(tmp_path, {"name": "widget-dev"})
    git("clone", "-q", "--bare", str(root), str(tmp_path / "bare.git"), cwd=tmp_path)
    git(
        "remote",
        "set-url",
        "origin",
        str(tmp_path / "origin/widget.git"),
        cwd=tmp_path / "bare.git",
    )
    tree = worktree(tmp_path / "bare.git", tmp_path / "wt")
    pin(tmp_path, "env_other")
    world.envs["env_dev"] = env("widget-dev")
    assert cc.main_checkout(tree) is None
    assert cc.resolve(tree, Runner(), cc.Out())[0] == "env_dev"


def test_a_submodule_resolves_environment_without_its_superprojects_pin(
    tmp_path: Path,
    world: World,  # noqa: F811
) -> None:
    lib = make_repo(tmp_path, {"name": "widget-dev"}, name="lib")
    main = tmp_path / "super"
    main.mkdir()
    git("init", "-q", "-b", "main", cwd=main)
    git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "lib", cwd=main)
    pin(main, "env_super")
    world.envs["env_dev"] = env("widget-dev")
    assert cc.main_checkout(main) is None and cc.main_checkout(main / "lib") is None
    assert cc.resolve(main / "lib", Runner(), cc.Out())[0] == "env_dev"


def test_this_repos_definition_resolves_environment_agent_skills_dev() -> None:
    text = (Path(__file__).resolve().parents[2] / DEFINITION).read_text()
    assert cc.ENVS.definition_of(text)["name"] == "agent-skills-dev"


def test_a_pin_that_is_no_id_resolves_environment_by_name(
    tree: Path,
    tmp_path: Path,
    world: World,  # noqa: F811
) -> None:
    world.envs["env_dev"] = env("widget-dev")
    for value in (None, 5):
        (tree / PIN).write_text(json.dumps({"remote": {"defaultEnvironmentId": value}}))
        assert cc.resolve(tree, Runner(), cc.Out())[0] == "env_dev"


def test_run_that_resolves_environment_with_no_name_to_look_up_asks_the_account_nothing(
    tmp_path: Path,
    world: World,  # noqa: F811
    capfd: pytest.CaptureFixture[str],
) -> None:
    root = make_repo(tmp_path, None)
    git("remote", "remove", "origin", cwd=root)
    assert "no origin remote" in refused(root, capfd)
    assert world.requests == []
