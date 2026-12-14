"""#4238: the push guards are the gatekeeper's, gatekeeper-hooks' Claude hooks run them, and the loop's guards leave
a developer's non-loop work alone: push_merge_guard skips a branch with no open PR into the base and a checkout whose
developer turned the loop off, heavy_run_guard skips that checkout too, while hold_guard and secret_env_guard stay
as they were."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from engineering.tests.test_git_pre_push import (  # noqa: F401  (isolated_git is an autouse fixture)
    GATEKEEPER,
    HOLD,
    MERGE,
    PRE_COMMIT,
    git,
    hook_entry,
    isolated_git,
    make_repo,
    merge_main,
    row,
    run_hook,
)

WRAPPERS = GATEKEEPER.parents[3] / "gatekeeper-hooks" / "hooks"
COMMANDS = {
    hook["command"].split("hooks/")[1].split('"')[0]: hook["command"]
    for entry in json.loads((WRAPPERS / "hooks-claude.json").read_text())["hooks"]["PreToolUse"]
    for hook in entry["hooks"]
}
# a gh that logs each call and answers from a state file: `pulls` for a PR list (`fail` makes it exit 1, `garbage`
# prints no JSON), the labels of an issue or PR, and one `labeled` event by @boss
FAKE_GH = """#!/usr/bin/env python3
import json, os, re, sys
open(os.environ["FAKE_GH_LOG"], "a").write(" ".join(sys.argv[1:]) + "\\n")
state = json.load(open(os.environ["FAKE_GH_STATE"]))
if state.get("fail"):
    sys.exit(1)
if state.get("garbage"):
    print("not json")
    sys.exit(0)
path = next((a for a in sys.argv[1:] if a.startswith("repos/")), "")
if re.search(r"/pulls$", path):
    print(json.dumps(state.get("pulls", [])))
elif path.endswith("/events"):
    print(json.dumps([{"event": "labeled", "label": {"name": "loop:hold"}, "actor": {"login": "boss"}}]))
else:
    n = path.rsplit("/", 1)[-1]
    print(json.dumps({"labels": [{"name": x} for x in state.get("labels", {}).get(n, [])]}))
"""
OPEN_INTO_MAIN = [{"number": 7, "body": "", "base": {"ref": "main"}}]
LOOP_OFF = "# mine\n\nEngineering loop: off\n"


class Forge:
    """The fake gh's state and log, and the env that puts it first on PATH."""

    def __init__(self, root: Path) -> None:
        bin_dir = root / "forge-bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(FAKE_GH)
        (bin_dir / "gh").chmod(0o755)
        self.state, self.log = root / "forge.json", root / "forge.log"
        self.env = {
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "FAKE_GH_STATE": str(self.state),
            "FAKE_GH_LOG": str(self.log),
        }
        self.set()

    def set(self, **state) -> None:
        self.state.write_text(json.dumps(state))
        self.log.write_text("")

    def asked(self) -> str:
        return self.log.read_text()


@pytest.fixture
def forge(tmp_path):
    return Forge(tmp_path)


class Checkout(Path):
    """A checkout's path that also knows its main checkout (``main``), where the untracked local files live."""

    main: Path


@pytest.fixture(params=["checkout", "worktree"])
def merged(request, tmp_path):
    """``pr`` holding a clean merge of ``main``, in the main checkout or a linked worktree of it."""
    repo = make_repo(tmp_path)
    if request.param == "checkout":
        where = repo
    else:
        git(repo, "checkout", "-q", "main")
        where = tmp_path / "wt"
        git(repo, "worktree", "add", "-q", str(where), "pr")
    merge_main(where)
    checkout = Checkout(where)
    checkout.main = repo
    return checkout


# --- push_merge_guard --git-pre-push: the open-PR scope ---


def test_a_branch_the_forge_says_has_no_open_pr_is_not_guarded(merged, forge):
    forge.set(pulls=[])
    assert run_hook(MERGE, merged, row(merged), env=forge.env) == (0, "")
    assert "pulls -f head=acme:pr -f state=open" in forge.asked()


def test_a_branch_with_an_open_pr_into_the_base_is_still_refused(merged, forge):
    forge.set(pulls=OPEN_INTO_MAIN)
    code, err = run_hook(MERGE, merged, row(merged), env=forge.env)
    assert code == 1 and "push_merge_guard: refused" in err


def test_an_open_pr_into_another_base_is_not_the_guards(merged, forge):
    forge.set(pulls=[{"number": 8, "base": {"ref": "release"}}])
    assert run_hook(MERGE, merged, row(merged), env=forge.env)[0] == 0
    forge.set(pulls=[{"number": 8, "base": {"ref": "release"}}, *OPEN_INTO_MAIN])
    assert run_hook(MERGE, merged, row(merged), env=forge.env)[0] == 1


@pytest.mark.parametrize(
    "state",
    [
        {"fail": True},  # gh refused or offline
        {"garbage": True},  # no JSON
        {"pulls": {"message": "Not Found"}},  # no list
        {"pulls": [{"number": 7}]},  # a PR whose base it can't read
        {"pulls": ["?"]},  # an entry it can't read
    ],
    ids=["offline", "garbage", "not-a-list", "no-base", "unreadable-entry"],
)
def test_an_answer_the_guard_cannot_read_keeps_it_on(merged, forge, state):
    forge.set(**state)
    code, err = run_hook(MERGE, merged, row(merged), env=forge.env)
    assert code == 1 and "push_merge_guard: refused" in err


def test_a_missing_gh_keeps_it_on(merged):
    env = {"PATH": "/usr/bin:/bin"}  # no gh at all
    assert run_hook(MERGE, merged, row(merged), env=env)[0] == 1


def test_a_repo_off_github_is_never_looked_up(merged, forge):
    git(merged, "remote", "set-url", "origin", "https://example.com/acme/widgets.git")
    forge.set(pulls=[])
    assert run_hook(MERGE, merged, row(merged), env=forge.env)[0] == 1
    assert forge.asked() == ""


def test_a_clean_push_never_asks_the_forge(tmp_path, forge):
    """The PR lookup runs only once a push would be refused, so an allowed push never waits on the network."""
    repo = make_repo(tmp_path)
    assert run_hook(MERGE, repo, row(repo), env=forge.env)[0] == 0
    assert forge.asked() == ""


def test_the_scope_is_looked_up_for_the_destination_branch(merged, forge):
    forge.set(pulls=[])
    oid = git(merged, "rev-parse", "HEAD")
    assert (
        run_hook(
            MERGE, merged, f"refs/heads/pr {oid} refs/heads/spike {'0' * 40}\n", env=forge.env
        )[0]
        == 0
    )
    assert "head=acme:spike" in forge.asked()


# --- the developer's loop opt-out ---


@pytest.mark.parametrize("name", ["CLAUDE.local.md", "AGENTS.local.md"])
def test_loop_off_in_a_local_file_skips_the_merge_guard(merged, forge, name):
    forge.set(pulls=OPEN_INTO_MAIN)
    (merged.main / name).write_text(
        LOOP_OFF
    )  # the main checkout's, which a linked worktree reads too
    assert run_hook(MERGE, merged, row(merged), env=forge.env) == (0, "")
    assert forge.asked() == ""


def test_other_words_in_a_local_file_keep_the_guard_on(merged, forge):
    forge.set(pulls=OPEN_INTO_MAIN)
    (merged.main / "CLAUDE.local.md").write_text(
        "Engineering loop: on\nI like the loop off on Fridays.\nEngineering loop: offline review\n"
    )
    assert run_hook(MERGE, merged, row(merged), env=forge.env)[0] == 1


def test_loop_off_never_lifts_the_legacy_layout_refusal(tmp_path):
    repo = tmp_path / "legacy"
    (repo / "docs" / "agents").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "docs" / "agents" / "loop.md").write_text("# legacy\n")
    (repo / "CLAUDE.local.md").write_text(LOOP_OFF)
    rows = f"refs/heads/feat {'a' * 40} refs/heads/feat {'0' * 40}\n"
    done = subprocess.run(
        [sys.executable, str(MERGE), "--git-pre-push"],
        input=rows,
        capture_output=True,
        text=True,
        cwd=repo,
        check=False,
    )
    assert done.returncode == 1 and "docs/agents/loop.md" in done.stderr


def test_loop_off_leaves_a_hold_in_force(merged, forge):
    """A hold is the owner's stop, not the loop's process: hold_guard reads only the label (#4238 leaves it as is)."""
    (merged.main / "CLAUDE.local.md").write_text(LOOP_OFF)
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    code, err = run_hook(HOLD, merged, row(merged), env=forge.env)
    assert code == 1 and "loop:hold" in err
    forge.set(pulls=OPEN_INTO_MAIN, labels={})
    assert run_hook(HOLD, merged, row(merged), env=forge.env)[0] == 0


# --- through the real pre-commit framework ---


@pytest.fixture
def pc(merged, forge, tmp_path):
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    git(merged, "config", "remote.origin.pushurl", str(bare))
    git(merged, "push", "-q", "origin", "main")
    (merged / ".pre-commit-config.yaml").write_text(
        "repos:\n  - repo: local\n    hooks:\n      - id: push-merge\n        name: push-merge\n"
        f"        entry: {hook_entry(MERGE)}\n        language: system\n        stages: [pre-push]\n"
        "        always_run: true\n        pass_filenames: false\n"
    )
    env = {**os.environ, **forge.env, "PRE_COMMIT_HOME": str(tmp_path / "pc-home")}
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "LOOP_MERGE_MAIN"):
        env.pop(name, None)
    subprocess.run(
        [*PRE_COMMIT, "install", "-t", "pre-push"],
        cwd=merged,
        env=env,
        check=True,
        capture_output=True,
    )

    def push():
        done = subprocess.run(
            ["git", "-C", str(merged), "push", "origin", "pr:pr"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        return done.returncode, done.stdout + done.stderr

    return push


def test_pre_commit_lets_a_spike_branch_push_a_clean_base_merge(pc, forge):
    forge.set(pulls=[])
    assert pc()[0] == 0


def test_pre_commit_still_refuses_it_on_a_pr_branch(pc, forge):
    forge.set(pulls=OPEN_INTO_MAIN)
    code, out = pc()
    assert code != 0 and "push_merge_guard: refused" in out


# --- gatekeeper-hooks' Claude hook commands, as Claude Code runs them, delegate to the gatekeeper's guards ---


def claude(command: str, cwd: Path, env: dict[str, str], plugin_root: Path = WRAPPERS.parent):
    payload = json.dumps({"tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": command}})
    done = subprocess.run(
        [
            "sh",
            "-c",
            COMMANDS[
                {"push": "push_merge_guard.py", "hold": "hold_guard.py"}[env.pop("_guard", "push")]
            ],
        ],
        input=payload,
        capture_output=True,
        text=True,
        env={**os.environ, **env, "CLAUDE_PLUGIN_ROOT": str(plugin_root)},
        check=False,
    )
    return done.returncode, done.stderr


def test_the_claude_hook_refuses_a_clean_base_merge_on_a_pr_branch(merged, forge):
    forge.set(pulls=OPEN_INTO_MAIN)
    code, err = claude("git push origin pr", merged, dict(forge.env))
    assert code == 2 and "push_merge_guard: refused" in err


def test_the_claude_hook_lets_a_spike_branch_through(merged, forge):
    forge.set(pulls=[])
    assert claude("git push origin pr", merged, dict(forge.env)) == (0, "")
    assert "head=acme:pr" in forge.asked()


def test_the_claude_hook_scopes_a_chained_merge_by_the_branch_it_checks_out(tmp_path, forge):
    repo = make_repo(tmp_path)
    git(repo, "checkout", "-q", "main")
    chained = "git checkout pr && git merge --no-edit main && git push"
    forge.set(pulls=OPEN_INTO_MAIN)
    code, err = claude(chained, repo, dict(forge.env))
    assert code == 2 and "merges the base into a PR branch" in err
    assert "head=acme:pr" in forge.asked()  # the branch checked out in the command, not main
    forge.set(pulls=[])
    assert claude(chained, repo, dict(forge.env))[0] == 0


def test_a_chained_push_naming_its_destination_is_scoped_by_it(tmp_path, forge):
    """A refspec names the pushed branch, even from a worktree the command makes, whose own branch can't be read."""
    repo = make_repo(tmp_path)
    git(repo, "checkout", "-q", "main")
    wt = tmp_path / "named-wt"
    command = f"git worktree add {wt} pr && cd {wt} && git merge --no-edit main && git push origin HEAD:spike"
    forge.set(pulls=[])
    assert claude(command, repo, dict(forge.env)) == (0, "")
    assert "head=acme:spike -f" in forge.asked()


def test_a_chained_merge_on_a_detached_commit_stays_guarded(tmp_path, forge):
    """A checkout of a commit, not a local branch, names no branch to look up, so the guard stays on."""
    repo = make_repo(tmp_path)
    sha = git(repo, "rev-parse", "pr")
    git(repo, "checkout", "-q", "main")
    forge.set(pulls=[])
    code, err = claude(
        f"git checkout -q {sha} && git merge --no-edit main && git push", repo, dict(forge.env)
    )
    assert code == 2 and "merges the base" in err
    assert forge.asked() == ""


def test_a_forced_push_is_looked_up_by_the_bare_branch_name(merged, forge):
    forge.set(pulls=[])
    assert claude("git push origin +pr", merged, dict(forge.env)) == (0, "")
    assert "head=acme:pr -f" in forge.asked()


def test_a_chained_merge_into_a_worktree_the_command_makes_stays_guarded(tmp_path, forge):
    repo = make_repo(tmp_path)
    git(repo, "checkout", "-q", "main")
    forge.set(pulls=[])
    wt = tmp_path / "new-wt"
    command = f"git worktree add {wt} pr && cd {wt} && git merge --no-edit main && git push"
    code, err = claude(command, repo, dict(forge.env))
    assert code == 2 and "merges the base" in err  # its branch can't be read before it exists


def test_the_claude_hook_names_a_hold(merged, forge):
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    code, err = claude("git push origin pr", merged, {**forge.env, "_guard": "hold"})
    assert code == 2 and "#7 is held" in err


@pytest.mark.parametrize("script", ["push_merge_guard.py", "hold_guard.py"])
def test_a_wrapper_run_as_git_pre_push_is_the_gatekeepers_guard(merged, forge, script):
    """The wrapper keeps `--git-pre-push`, so a project wired to the hooks package's path keeps its guard."""
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    code, err = run_hook(WRAPPERS / script, merged, row(merged), env=forge.env)
    assert code == 1 and "refused" in err


@pytest.mark.parametrize(
    "script", ["push_merge_guard.py", "hold_guard.py", "heavy_run_guard.py", "secret_env_guard.py"]
)
def test_without_the_gatekeeper_skill_each_hook_allows_and_says_so(tmp_path, script):
    """A hooks folder with no gatekeeper skill anywhere it looks: the guard is off, never a blocked Bash call."""
    lone = tmp_path / "a" / "b" / "c" / "gatekeeper-hooks" / "hooks"
    shutil.copytree(WRAPPERS, lone, ignore=shutil.ignore_patterns("__pycache__"))
    payload = json.dumps(
        {"tool_name": "Bash", "cwd": str(tmp_path), "tool_input": {"command": "git push; env"}}
    )
    done = subprocess.run(
        [sys.executable, str(lone / script)],
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0
    assert "found no gatekeeper skill" in done.stderr and "guards are off" in done.stderr


@pytest.mark.parametrize(
    "layout",
    [
        ".claude/skills/gatekeeper/scripts",
        ".agents/skills/gatekeeper/scripts",
        "apm_modules/kzarzycki/agent-skills/gatekeeper/skills/gatekeeper/scripts",
    ],
)
def test_an_installed_hook_finds_the_gatekeeper_skill_apm_deployed(tmp_path, layout):
    """APM puts the hooks in `<project>/.claude/hooks/gatekeeper-hooks/hooks/` and the skill they depend on beside
    them; each place it may land is found."""
    project = tmp_path / "project"
    hooks = project / ".claude" / "hooks" / "gatekeeper-hooks" / "hooks"
    shutil.copytree(WRAPPERS, hooks, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(GATEKEEPER, project / layout, ignore=shutil.ignore_patterns("__pycache__"))
    sys.path.insert(0, str(hooks))
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "heavy_run_guard_layout", hooks / "heavy_run_guard.py"
        )
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
    finally:
        sys.path.remove(str(hooks))
    assert guard.gatekeeper_scripts(hooks) == project / layout


# --- heavy_run_guard and the opt-out; secret_env_guard stays universal ---


def _heavy():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "heavy_run_guard_scope", WRAPPERS / "heavy_run_guard.py"
    )
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    return guard


HEAVY = _heavy()
HOST = {"RUNNER_SERVER_URL": "http://127.0.0.1:1"}


def call(command: str, cwd: Path) -> dict:
    return {"tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": command}}


@pytest.fixture
def gated(tmp_path):
    repo = tmp_path / "gated"
    (repo / ".git").mkdir(parents=True)
    (repo / ".gatekeeper.yml").write_text("checks:\n  gate: mise run check\n")
    return repo


@pytest.mark.parametrize("name", ["CLAUDE.local.md", "AGENTS.local.md"])
def test_loop_off_lets_a_heavy_run_and_a_poll_loop_through(gated, name):
    assert HEAVY.verdict(call("pytest", gated), HOST)[0] == 2
    assert HEAVY.verdict(call("sleep 60", gated), {})[0] == 2
    (gated / name).write_text("engineering loop: OFF\n")
    assert HEAVY.verdict(call("pytest", gated), HOST) == (0, "")
    assert HEAVY.verdict(call("sleep 60", gated), {}) == (0, "")


def test_loop_off_at_a_linked_worktrees_main_checkout_counts(gated, tmp_path):
    main = gated
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n")
    (wt / ".gatekeeper.yml").write_text("checks:\n  gate: mise run check\n")
    assert HEAVY.verdict(call("pytest", wt), HOST)[0] == 2
    (main / "CLAUDE.local.md").write_text(LOOP_OFF)
    assert HEAVY.verdict(call("pytest", wt), HOST) == (0, "")


def test_a_relative_gitdir_is_read_from_the_worktree(gated, tmp_path):
    common = HEAVY.sys.modules["_guard_common"]
    (gated / ".git" / "worktrees" / "wt").mkdir(parents=True)
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text("gitdir: ../gated/.git/worktrees/wt\n")
    assert common.main_checkout(wt) == gated
    (wt / ".git").write_text("gitdir: ../gated/.git\n")  # a submodule-style gitdir, no worktree
    assert common.main_checkout(wt) is None
    (wt / ".git").write_text("nonsense\n")
    assert common.main_checkout(wt) is None
    (wt / ".git").write_text(
        "../gated/.git/worktrees/wt\n"
    )  # a path with no `gitdir:` is no worktree link
    assert common.main_checkout(wt) is None
    assert common.main_checkout(gated) is None  # a main checkout's .git is a directory
    assert common.loop_off(tmp_path / "nowhere") is False
    loose = tmp_path / "loose"  # no checkout: a local file outside one opts nothing out
    loose.mkdir()
    (loose / "CLAUDE.local.md").write_text(LOOP_OFF)
    assert common.loop_off(loose) is False


def test_loop_off_keeps_the_legacy_layout_fail_closed(tmp_path):
    legacy = tmp_path / "legacy"
    (legacy / ".git").mkdir(parents=True)
    (legacy / "docs" / "agents").mkdir(parents=True)
    (legacy / "docs" / "agents" / "gatekeeper.md").write_text("# legacy\n")
    (legacy / "CLAUDE.local.md").write_text(LOOP_OFF)
    code, err = HEAVY.verdict(call("pytest", legacy), HOST)
    assert code == 2 and "docs/agents/gatekeeper.md" in err


def test_the_secret_guard_ignores_the_opt_out(gated):
    (gated / "CLAUDE.local.md").write_text(LOOP_OFF)
    payload = json.dumps(call("env", gated))
    done = subprocess.run(
        [sys.executable, str(WRAPPERS / "secret_env_guard.py")],
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2 and "secret_env_guard" in done.stderr


def test_the_gatekeeper_package_stays_dependency_free():
    """gatekeeper is agent-independent: gatekeeper-hooks depends on it, never the reverse."""
    import yaml

    root = GATEKEEPER.parents[2]
    assert yaml.safe_load((root / "apm.yml").read_text())["dependencies"]["apm"] == []
    assert "dependencies" not in json.loads((root / ".claude-plugin" / "plugin.json").read_text())
    hooks = yaml.safe_load((root.parent / "gatekeeper-hooks" / "apm.yml").read_text())
    assert hooks["target"] == "claude"
    assert [d["git"] for d in hooks["dependencies"]["apm"]] == ["kzarzycki/agent-skills/gatekeeper"]
    assert not (root.parent / "gatekeeper-hooks" / ".claude-plugin").exists()


@pytest.mark.parametrize("script", ["_guard_common.py", "push_merge_guard.py", "hold_guard.py"])
def test_the_gatekeepers_guards_import_only_the_standard_library(script):
    import ast

    tree = ast.parse((GATEKEEPER / script).read_text(), feature_version=(3, 9))
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert imported - {"__future__", "_guard_common"} <= set(sys.stdlib_module_names)


def _own_pre_push_hooks() -> list[dict]:
    import yaml

    config = yaml.safe_load((GATEKEEPER.parents[3] / ".pre-commit-config.yaml").read_text())
    hooks = [h for repo in config["repos"] for h in repo["hooks"]]
    return [h for h in hooks if h["id"] in ("push_merge_guard", "hold_guard")]


@pytest.mark.parametrize(
    "installed", [".agents/skills/gatekeeper/scripts", None], ids=["installed", "missing"]
)
def test_the_repos_own_pre_push_entries_run_the_gatekeepers_guards(
    merged, forge, tmp_path, installed
):
    """This repo's `.pre-commit-config.yaml` runs the gatekeeper skill's guards from where the project installed it,
    through the real pre-commit; with no copy anywhere, a gated repo's push fails naming agent:sync (#246)."""
    import yaml

    hooks = _own_pre_push_hooks()
    assert [h["id"] for h in hooks] == ["push_merge_guard", "hold_guard"]
    assert all(
        "gatekeeper/scripts/" in h["entry"] and "engineering-hooks" not in h["entry"] for h in hooks
    )
    if installed:
        shutil.copytree(
            GATEKEEPER, merged / installed, ignore=shutil.ignore_patterns("__pycache__")
        )
    (merged / ".pre-commit-config.yaml").write_text(
        yaml.safe_dump({"repos": [{"repo": "local", "hooks": hooks}]}, sort_keys=False)
    )
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    git(merged, "config", "remote.origin.pushurl", str(bare))
    git(merged, "push", "-q", "origin", "main")
    env = {**os.environ, **forge.env, "PRE_COMMIT_HOME": str(tmp_path / "pc-home")}
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "LOOP_MERGE_MAIN"):
        env.pop(name, None)
    subprocess.run(
        [*PRE_COMMIT, "install", "-t", "pre-push"],
        cwd=merged,
        env=env,
        check=True,
        capture_output=True,
    )
    forge.set(pulls=OPEN_INTO_MAIN)
    done = subprocess.run(
        ["git", "-C", str(merged), "push", "origin", "pr:pr"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert done.returncode != 0
    expected = (
        "push_merge_guard: refused"
        if installed
        else "found no gatekeeper skill holding push_merge_guard.py"
    )
    assert expected in done.stdout + done.stderr
