"""The cloud-run hook in a checkout with no pin of its own, on real ``git worktree add`` worktrees: the project's
committed environment definition, or its main checkout's pin, is what turns it on (#4986)."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "cloud_run_guard_worktrees", PACKAGE / "hooks" / "cloud_run_guard.py"
)
assert spec and spec.loader
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

DEFINITION = ".claude/claude-cloud-environment.json"
PIN = ".claude/settings.local.json"
ALLOWED = (0, guard.NOTICE)


def git(*args: str, cwd: Path) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def pin(root: Path, value: object = "env_main") -> None:
    write(root / PIN, json.dumps({"remote": {"defaultEnvironmentId": value}}))


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home directory with no settings of the machine's own."""
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setattr(Path, "home", staticmethod(lambda: path))
    return path


def make_repo(path: Path, files: dict[str, str]) -> Path:
    path.mkdir()
    # the hook reads the branch from the HEAD file, which a reftable repository (the suite's default under git 2.45+)
    # fills with a placeholder; an older git ignores this setting
    git("-c", "init.defaultRefFormat=files", "init", "-q", "-b", "main", cwd=path)
    for name, text in {"README.md": "x\n", "sub/a.txt": "x\n", **files}.items():
        write(path / name, text)
    git("add", "-A", cwd=path)
    git("commit", "-q", "-m", "one", cwd=path)
    return path


def worktree(repo: Path, at: Path, branch: str = "feature") -> Path:
    git("worktree", "add", "-q", "-b", branch, str(at), cwd=repo)
    return at


@pytest.fixture
def defined(tmp_path: Path) -> Path:
    """A fresh worktree of a repo that commits a definition and pins nothing."""
    return worktree(make_repo(tmp_path / "main", {DEFINITION: "{}"}), tmp_path / "wt")


@pytest.fixture
def plain(tmp_path: Path) -> Path:
    """A fresh worktree of a repo with neither a definition nor a pin."""
    return worktree(make_repo(tmp_path / "main", {}), tmp_path / "wt")


def verdict(cwd: Path, command: str = "mise run check") -> tuple[int, str]:
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)}
    return guard.verdict(payload, {})


def test_an_unpinned_worktree_of_a_repo_with_a_definition_is_refused_naming_the_run_call(
    defined: Path,
) -> None:
    code, line = verdict(defined)
    assert code == 2
    assert f"claude_cloud.py run --checkout {defined} -- 'mise run check'" in line
    assert "LOOP_HOST_RUN=<reason> mise run check" in line
    assert verdict(defined / "sub")[0] == 2  # from a subdirectory too
    assert verdict(defined, "git status") == (0, "")


def test_an_unpinned_worktree_is_refused_by_the_command_the_package_registers(
    defined: Path, home: Path
) -> None:
    """The hook as Claude Code runs it: the registered command, the call's JSON on stdin."""
    registered = json.loads((PACKAGE / "hooks" / "hooks-claude.json").read_text())
    (command,) = [h["command"] for e in registered["hooks"]["PreToolUse"] for h in e["hooks"]]
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_REMOTE"}
    env |= {"CLAUDE_PLUGIN_ROOT": str(PACKAGE), "PLUGIN_ROOT": str(PACKAGE), "HOME": str(home)}

    def call(line: str) -> subprocess.CompletedProcess:
        payload = {"tool_name": "Bash", "tool_input": {"command": line}, "cwd": str(defined)}
        return subprocess.run(
            ["sh", "-c", command],
            input=json.dumps(payload),
            env=env,
            check=False,
            capture_output=True,
            text=True,
        )

    refused = call("mise run check")
    assert refused.returncode == 2 and "claude_cloud.py run --checkout" in refused.stderr
    assert call("LOOP_HOST_RUN=device mise run check").returncode == 0


def test_an_unpinned_worktree_is_left_alone_by_guard_off_ignore_branches_and_the_host_prefix(
    defined: Path,
) -> None:
    settings = defined / ".agents" / "cloud-run.yml"
    write(settings, "guard: off\n")
    assert verdict(defined) == (0, "")
    write(settings, "ignore_branches: [feat*]\n")
    assert verdict(defined) == (0, "")
    settings.unlink()
    assert verdict(defined, "LOOP_HOST_RUN=device mise run check") == (0, "")
    assert verdict(defined)[0] == 2


def test_worktree_local_layer_the_main_checkouts_settings_apply_below_the_worktrees_own(
    defined: Path, tmp_path: Path
) -> None:
    write(tmp_path / "main" / ".agents" / "cloud-run.local.yml", "guard: off\n")
    assert verdict(defined) == (0, "")
    write(defined / ".agents" / "cloud-run.local.yml", "guard: on\n")
    assert verdict(defined)[0] == 2


def test_an_unpinned_worktree_is_refused_through_its_main_checkouts_pin(
    plain: Path, tmp_path: Path
) -> None:
    assert verdict(plain) == ALLOWED
    pin(tmp_path / "main")
    assert verdict(plain)[0] == 2
    assert verdict(tmp_path / "main")[0] == 2


def test_an_unpinned_worktree_with_a_relative_gitdir_finds_its_main_checkout(
    plain: Path, tmp_path: Path
) -> None:
    pin(tmp_path / "main")
    (plain / ".git").write_text("gitdir: ../main/.git/worktrees/wt\n")
    assert verdict(plain)[0] == 2


def test_an_unpinned_worktree_of_a_repo_with_neither_gets_the_notice(
    plain: Path, tmp_path: Path
) -> None:
    assert verdict(plain) == ALLOWED
    assert verdict(tmp_path / "main") == ALLOWED
    for value in (None, "", 5):  # no environment's id
        pin(tmp_path / "main", value)
        assert verdict(plain) == ALLOWED


def test_an_unpinned_worktree_of_a_bare_repo_never_reads_a_pin_beside_the_repo(
    tmp_path: Path,
) -> None:
    make_repo(tmp_path / "main", {})
    git("clone", "-q", "--bare", str(tmp_path / "main"), str(tmp_path / "bare.git"), cwd=tmp_path)
    tree = worktree(tmp_path / "bare.git", tmp_path / "wt")
    pin(tmp_path)  # another project's: the folder the bare repository is in
    assert verdict(tree) == ALLOWED


def test_an_unpinned_worktree_is_no_submodule_whose_superproject_is_pinned(tmp_path: Path) -> None:
    make_repo(tmp_path / "lib", {})
    main = make_repo(tmp_path / "main", {})
    add = ("-c", "protocol.file.allow=always", "submodule", "add", "-q")
    git(*add, str(tmp_path / "lib"), "lib", cwd=main)
    pin(main)
    assert (main / "lib" / ".git").is_file()
    assert verdict(main / "lib") == ALLOWED


def test_an_unpinned_worktree_with_a_broken_git_file_gets_the_notice(
    plain: Path, tmp_path: Path
) -> None:
    pin(tmp_path / "main")
    shutil.rmtree(tmp_path / "main" / ".git" / "worktrees")  # pruned
    assert verdict(plain) == ALLOWED
    (plain / ".git").write_text("not a gitdir line\n")
    assert verdict(plain) == ALLOWED


def test_an_unpinned_worktree_is_judged_with_no_subprocess_and_no_network(
    plain: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pin(tmp_path / "main")

    def refused(*_a: object, **_k: object) -> None:
        raise AssertionError("the hook reads files only")

    for module, name in ((subprocess, "Popen"), (os, "system"), (socket, "socket")):
        monkeypatch.setattr(module, name, refused)
    assert verdict(plain)[0] == 2
