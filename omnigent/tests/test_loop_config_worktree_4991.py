"""#4991: in a linked worktree `loop_config.py` reads the main checkout's gitignored `.agents/loop.local.yml` below the
worktree's own, key by key, on real `git worktree add` worktrees."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from test_loop_config import LC, cli
from test_omnigent_agent import omnigent_agent

WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)
LOCAL = ".agents/loop.local.yml"


def git(*args: str, cwd: Path) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def write(root: Path, text: str, name: str = LOCAL) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def main(tmp_path: Path) -> Path:
    root = tmp_path / "main"
    root.mkdir()
    git("init", "-q", "-b", "main", cwd=root)
    write(root, "agents:\n  lead: {model: m-repo, effort: low}\n", ".agents/loop.yml")
    write(root, "*.local.yml\n", ".gitignore")
    git("add", "-A", cwd=root)
    git("commit", "-q", "-m", "one", cwd=root)
    return root


@pytest.fixture
def tree(main: Path, tmp_path: Path) -> Path:
    git("worktree", "add", "-q", "-b", "feature", str(tmp_path / "wt"), cwd=main)
    return tmp_path / "wt"


def test_worktree_local_layer_the_main_checkouts_value_applies_and_the_worktrees_own_wins(
    main: Path, tree: Path
) -> None:
    theirs = write(main, "agents:\n  lead: {model: m-main, effort: high}\n")
    assert LC.load_config(tree).value("agents", "lead", "model") == ("m-main", str(theirs))
    own = write(tree, "agents:\n  lead: {model: m-own}\n")
    config = LC.load_config(tree)
    assert config.value("agents", "lead", "model") == ("m-own", str(own))
    assert config.value("agents", "lead", "effort") == ("high", str(theirs))  # key by key
    assert LC.resolve(config, "lead")["effort"] == ("high", "main checkout")
    # the main checkout reads its own file once, and nothing of the worktree's
    assert [layer.name for layer in LC.load_config(main).layers] == ["defaults", "repo", "checkout"]


def test_worktree_local_layer_show_names_the_file_each_value_came_from(
    main: Path, tree: Path
) -> None:
    theirs = write(main, "agents:\n  lead: {effort: high}\n")
    own = write(tree, "agents:\n  lead: {model: m-own}\n")
    done = cli("show", "--role", "lead", home=Path.home(), cwd=tree)
    lines = done.stdout.splitlines()
    assert f"agents.lead.effort: high  # {theirs}" in lines
    assert f"lead.effort: high  # {theirs}" in lines
    assert f"lead.model: m-own  # {own}" in lines


def test_worktree_local_layer_a_bad_main_file_is_refused_naming_it(main: Path, tree: Path) -> None:
    theirs = write(main, "host: {name: h}\n")
    with pytest.raises(LC.ConfigError, match="host: describes one machine") as refused:
        LC.load_config(tree)
    assert str(theirs) in str(refused.value)


def test_worktree_local_layer_the_main_files_setup_is_found_from_the_main_checkout(
    main: Path, tree: Path
) -> None:
    theirs = write(main, "setup: mine.yml\n")
    with pytest.raises(LC.ConfigError, match="is not there") as refused:
        LC.load_config(tree)
    assert str(refused.value).startswith(f"{theirs}: ")
    write(main, "backend: omnigent\n", "mine.yml")
    assert LC.load_config(tree).value("backend") == ("omnigent", str(main / "mine.yml"))
    write(tree, "setup: own.yml\n")  # the worktree's own `setup:` wins
    write(tree, "backend: native\n", "own.yml")
    assert LC.load_config(tree).value("backend") == ("native", str(tree / "own.yml"))


def test_worktree_local_layer_the_retired_prose_line_is_found_in_the_main_checkout(
    main: Path, tree: Path
) -> None:
    held = write(main, "Engineering loop: off\n", "CLAUDE.local.md")
    assert LC.retired_line_files(tree) == [held]


def test_worktree_local_layer_an_edit_in_the_main_checkout_reaches_a_running_reader(
    main: Path, tree: Path
) -> None:
    for number, model in enumerate(("m-one", "m-two"), 1):
        os.utime(write(main, f"agents:\n  lead: {{model: {model}}}\n"), ns=(number, number))
        assert omnigent_agent.agent_config(str(tree)).value("agents", "lead", "model")[0] == model


def test_worktree_local_layer_a_bare_repository_or_a_submodule_has_no_main_checkout(
    main: Path, tmp_path: Path
) -> None:
    git("clone", "-q", "--bare", str(main), str(tmp_path / "bare.git"), cwd=tmp_path)
    git("worktree", "add", "-q", str(tmp_path / "bt"), "main", cwd=tmp_path / "bare.git")
    write(tmp_path, "agents: {model: m-other}\n")  # beside the bare repository: another project's
    assert LC.main_checkout(tmp_path / "bt") is None
    assert LC.load_config(tmp_path / "bt").value("agents", "model") == (None, "")
    assert LC.main_of_gitdir(tmp_path / "sub", "gitdir: ../main/.git/modules/sub\n") is None


def test_worktree_local_layer_on_another_host_is_read_there(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A start on another host reads the main checkout's file through that host's file route."""
    files = {
        "/there/wt/.git": "gitdir: /there/main/.git/worktrees/wt\n",
        "/there/main/.git/HEAD": "x",
        f"/there/main/{LOCAL}": "agents:\n  lead: {model: m-far}\n",
    }

    def listing(_og: object, _host: str, folder: str, _what: str) -> list[str]:
        under = folder.rstrip("/") + "/"
        names = {k[len(under) :].split("/")[0] for k in files if k.startswith(under)}
        if not names:
            raise omnigent_agent.Gone(folder)
        return sorted(names)

    monkeypatch.setattr(omnigent_agent, "host_listing", listing)
    monkeypatch.setattr(omnigent_agent, "host_file", lambda _og, _host, path: files.get(path))
    monkeypatch.setattr(omnigent_agent, "_CONFIGS", {})
    og = object.__new__(omnigent_agent.Omnigent)
    og.host_id, og.loops = "here", {}
    monkeypatch.setattr(omnigent_agent.Omnigent, "hosts", lambda _self: {"far": "far"})
    found = omnigent_agent.agent_config("/there/wt", og, "far").value("agents", "lead", "model")
    assert found == ("m-far", f"/there/main/{LOCAL}")
    assert og.main_local("/there/main", "far") == ("", None)  # its .git is a folder
