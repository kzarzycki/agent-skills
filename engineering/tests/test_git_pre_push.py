"""`--git-pre-push` mode of push_merge_guard.py and hold_guard.py: git's pre-push ref rows on stdin, in a real
checkout and a linked worktree; the PreToolUse JSON mode stays as it was (#3849)."""

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
# the guards are the gatekeeper's (#4238): git's pre-push hook runs these files, gatekeeper-hooks' wrappers too
GATEKEEPER = ROOT / "gatekeeper" / "skills" / "gatekeeper" / "scripts"
MERGE = GATEKEEPER / "push_merge_guard.py"
HOLD = GATEKEEPER / "hold_guard.py"
WRAPPERS = ROOT / "gatekeeper-hooks" / "hooks"
ZERO = "0" * 40
FAKE_GH = """#!/usr/bin/env python3
import json, os, re, sys
if os.environ.get("FAKE_GH_OFFLINE"):
    sys.exit(1)
state = json.load(open(os.environ["FAKE_GH_STATE"]))
path = next((a for a in sys.argv[1:] if a.startswith("repos/")), "")
if re.search(r"/pulls$", path):
    print(json.dumps(state["pulls"]))
elif path.endswith("/events"):
    print(json.dumps([{"event": "labeled", "label": {"name": "loop:hold"}, "actor": {"login": "boss"}}]))
else:
    n = path.rsplit("/", 1)[-1]
    print(json.dumps({"labels": [{"name": x} for x in state["labels"].get(n, [])]}))
"""


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch, tmp_path):
    """No global git config (an `init.templateDir` would install hooks into the temp repos), and an offline `gh` first
    on PATH, so the merge guard's open-PR scope (#4238) never asks the real forge about the fixture's `acme/widgets`;
    a test that needs answers puts its own fake first."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    # the fixtures' origin is a GitHub ssh URL no test reaches: fail at once rather than wait on the network
    monkeypatch.setenv("GIT_SSH_COMMAND", "false")
    offline = tmp_path / "offline-bin"
    offline.mkdir()
    (offline / "gh").write_text("#!/bin/sh\nexit 1\n")
    (offline / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{offline}:{os.environ['PATH']}")


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def commit(repo, name, text):
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", f"{name} {text}")


def make_repo(root: Path, conflict: bool = False) -> Path:
    repo = root / "repo"
    repo.mkdir(parents=True)
    # a gated repo: the gatekeeper's policy at its root is what the guards activate on
    (repo / ".gatekeeper.yml").write_text("checks:\n  gate: mise run check\n")
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    git(repo, "remote", "add", "origin", "git@github.com:acme/widgets.git")
    commit(repo, "shared.txt", "base\n")
    git(repo, "add", ".gatekeeper.yml")
    git(repo, "commit", "-q", "-m", "gate")
    git(repo, "branch", "pr")
    commit(repo, "shared.txt" if conflict else "theirs.txt", "main\n")
    git(repo, "update-ref", "refs/remotes/origin/main", "main")
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    git(repo, "checkout", "-q", "pr")
    commit(repo, "shared.txt" if conflict else "mine.txt", "pr\n")
    return repo


@pytest.fixture(params=["checkout", "worktree"])
def where(request, tmp_path):
    """The directory a hook runs in: the main checkout, or a linked worktree on ``pr`` of it."""
    repo = make_repo(tmp_path)
    if request.param == "checkout":
        return repo
    git(repo, "checkout", "-q", "main")
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", str(wt), "pr")
    return wt


def merge_main(where, conflict=False):
    if conflict:
        subprocess.run(
            ["git", "-C", str(where), "merge", "-q", "main"], capture_output=True, check=False
        )
        (where / "shared.txt").write_text("resolved\n")
        git(where, "add", "shared.txt")
        git(where, "commit", "-q", "-m", "merge main")
    else:
        git(where, "merge", "-q", "--no-edit", "main")


def run_hook(
    script, where, rows, env=None, flag="--git-pre-push", url="git@github.com:acme/widgets.git"
):
    # git exports GIT_DIR and friends to a hook; the guard must not trust them
    git_env = {
        "GIT_DIR": str(git(where, "rev-parse", "--absolute-git-dir")),
        "GIT_INDEX_FILE": "bogus",
    }
    done = subprocess.run(
        [sys.executable, str(script), flag, "origin", url],
        input=rows,
        capture_output=True,
        text=True,
        cwd=where,
        env={**os.environ, **git_env, **(env or {})},
        check=False,
    )
    return done.returncode, done.stderr


def row(where, ref="refs/heads/pr", oid=None, remote_oid=ZERO):
    oid = oid or git(where, "rev-parse", "HEAD")
    return f"{ref} {oid} {ref} {remote_oid}\n"


def test_a_clean_merge_of_the_base_is_refused(where):
    merge_main(where)
    code, err = run_hook(MERGE, where, row(where))
    assert code == 1 and "push_merge_guard: refused" in err and "LOOP_MERGE_MAIN" in err


def test_a_conflict_resolving_merge_a_plain_push_and_a_deletion_are_allowed(where, tmp_path):
    assert run_hook(MERGE, where, row(where))[0] == 0  # no merge
    assert run_hook(MERGE, where, row(where, oid=ZERO))[0] == 0  # deletion
    assert run_hook(MERGE, where, "")[0] == 0  # empty stdin
    assert run_hook(MERGE, where, "garbage\n")[0] == 0  # unreadable rows


def test_a_conflict_resolving_merge_is_allowed(tmp_path):
    repo = make_repo(tmp_path, conflict=True)
    merge_main(repo, conflict=True)
    assert run_hook(MERGE, repo, row(repo))[0] == 0


def test_the_bypass_allows_a_clean_merge(where):
    merge_main(where)
    assert run_hook(MERGE, where, row(where), env={"LOOP_MERGE_MAIN": "land-conflict"})[0] == 0


def test_hook_and_check_a_repo_without_gatekeeper_yml_is_skipped(where):
    merge_main(where)
    assert run_hook(MERGE, where, row(where))[0] == 1
    (where / ".gatekeeper.yml").unlink()
    assert run_hook(MERGE, where, row(where))[0] == 0


def test_hook_and_check_gatekeeper_yml_alone_gates_whatever_the_loop_config_says(where):
    """No docs/agents/ at all, and the loop config keeps workers on hosts: the policy file alone makes the repo gated,
    so the merge guard still refuses a clean base merge."""
    assert not (where / "docs").exists()
    (where / ".agents").mkdir(exist_ok=True)
    (where / ".agents" / "loop.yml").write_text("cloud:\n  worker: none\n")
    merge_main(where)
    code, err = run_hook(MERGE, where, row(where))
    assert code == 1 and "refused" in err


def test_hook_and_check_the_hold_guard_skips_a_repo_without_gatekeeper_yml(held):
    held.set_state({"7": ["loop:hold"]})
    assert held()[0] == 1
    (held.where / ".gatekeeper.yml").unlink()
    assert held()[0] == 0


def test_the_pre_tool_use_json_mode_is_unchanged(where):
    merge_main(where)
    payload = {
        "tool_name": "Bash",
        "cwd": str(where),
        "tool_input": {"command": "git push origin pr"},
    }
    done = subprocess.run(
        [sys.executable, str(MERGE)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2 and "refused" in done.stderr


@pytest.fixture
def held(where, tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    state = tmp_path / "state.json"

    def set_state(labels):
        state.write_text(
            json.dumps({"labels": labels, "pulls": [{"number": 7, "body": "Closes #5"}]})
        )

    set_state({})

    def call(rows=None, **extra):
        env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_GH_STATE": str(state), **extra}
        return run_hook(HOLD, where, rows if rows is not None else row(where), env=env)

    call.set_state = set_state
    call.where = where
    return call


def test_a_held_branch_is_refused_naming_the_hold(held):
    held.set_state({"7": ["loop:hold"]})
    code, err = held()
    assert code == 1 and "#7" in err and "loop:hold" in err and "@boss" in err
    held.set_state({"5": ["loop:hold"]})  # the issue the PR closes
    assert held()[0] == 1


def test_an_unheld_branch_a_deletion_and_empty_input_are_allowed(held):
    assert held()[0] == 0
    held.set_state({"7": ["loop:hold"]})
    assert held(row(held.where, oid=ZERO))[0] == 0
    assert held("")[0] == 0


def test_the_destination_branch_is_the_remote_ref(held):
    held.set_state({"7": ["loop:hold"]})
    oid = git(held.where, "rev-parse", "HEAD")
    assert held(f"refs/heads/local {oid} refs/heads/pr {ZERO}\n")[0] == 1


def test_an_offline_gh_or_a_missing_gh_fails_open(held, tmp_path):
    held.set_state({"7": ["loop:hold"]})
    assert held(FAKE_GH_OFFLINE="1")[0] == 0
    code, _ = run_hook(HOLD, held.where, row(held.where), env={"PATH": "/nonexistent"})
    assert code == 0


def test_hold_guard_pre_tool_use_json_mode_is_unchanged(held):
    held.set_state({"7": ["loop:hold"]})
    env = {
        **os.environ,
        "PATH": f"{Path(held.where).parent / 'bin'}:{os.environ['PATH']}",
        "FAKE_GH_STATE": str(Path(held.where).parent / "state.json"),
    }
    payload = {
        "tool_name": "Bash",
        "cwd": str(held.where),
        "tool_input": {"command": "git push origin pr"},
    }
    done = subprocess.run(
        [sys.executable, str(HOLD)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert done.returncode == 2 and "loop:hold" in done.stderr


# --- through the `pre-commit` framework (stages: [pre-push]), which eats git's stdin and exports
# PRE_COMMIT_LOCAL_BRANCH / PRE_COMMIT_REMOTE_BRANCH / PRE_COMMIT_TO_REF instead (#3880) ---

PRE_COMMIT = [shutil.which("pre-commit")] if shutil.which("pre-commit") else ["uvx", "pre-commit"]


def hook_entry(script):
    return (
        "bash -c 'unset $(git rev-parse --local-env-vars); "
        f"exec {sys.executable} {script} --git-pre-push'"
    )


@pytest.fixture
def pc(where, tmp_path):
    """A real `pre-commit install -t pre-push` in `where` whose `origin` is a local bare repo standing in for GitHub."""
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    git(where, "config", "remote.origin.pushurl", str(bare))  # origin's URL stays GitHub's
    git(where, "push", "-q", "origin", "main")  # the default branch origin names
    git(where, "update-ref", "refs/remotes/origin/main", "main")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"labels": {}, "pulls": [{"number": 7, "body": "Closes #5"}]}))
    hooks = "".join(
        f"      - id: {name}\n        name: {name}\n        entry: {hook_entry(script)}\n"
        "        language: system\n        stages: [pre-push]\n        always_run: true\n"
        "        pass_filenames: false\n"
        for name, script in (("push-merge", MERGE), ("hold", HOLD))
    )
    (where / ".pre-commit-config.yaml").write_text(f"repos:\n  - repo: local\n    hooks:\n{hooks}")
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "FAKE_GH_STATE": str(state),
        "PRE_COMMIT_HOME": str(tmp_path / "pc-home"),
    }
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "LOOP_MERGE_MAIN"):
        env.pop(name, None)
    subprocess.run(
        [*PRE_COMMIT, "install", "-t", "pre-push"],
        cwd=where,
        env=env,
        check=True,
        capture_output=True,
    )

    def push(branch="pr", **extra):
        done = subprocess.run(
            ["git", "-C", str(where), "push", "origin", f"{branch}:{branch}"],
            capture_output=True,
            text=True,
            env={**env, **extra},
            check=False,
        )
        return done.returncode, done.stdout + done.stderr

    push.where = where
    push.state = state
    return push


def test_pre_commit_refuses_a_clean_base_merge_on_a_new_branch_push(pc):
    merge_main(pc.where)
    code, out = pc()
    assert code != 0 and "push_merge_guard: refused" in out


def test_pre_commit_refuses_a_clean_base_merge_on_an_update_push(pc):
    assert pc()[0] == 0  # the new branch, no merge
    merge_main(pc.where)
    code, out = pc()
    assert code != 0 and "push_merge_guard: refused" in out


def test_pre_commit_allows_a_plain_push_and_the_bypass(pc):
    assert pc()[0] == 0
    commit(pc.where, "more.txt", "more\n")
    assert pc()[0] == 0  # update
    merge_main(pc.where)
    assert pc(LOOP_MERGE_MAIN="land-conflict")[0] == 0


def test_pre_commit_refuses_a_held_branch(pc):
    pc.state.write_text(
        json.dumps({"labels": {"7": ["loop:hold"]}, "pulls": [{"number": 7, "body": "Closes #5"}]})
    )
    code, out = pc()
    assert code != 0 and "loop:hold" in out
    pc.state.write_text(json.dumps({"labels": {}, "pulls": []}))
    assert pc()[0] == 0


@pytest.fixture
def pre_commit_env(monkeypatch):
    for name in ("PRE_COMMIT_LOCAL_BRANCH", "PRE_COMMIT_REMOTE_BRANCH", "PRE_COMMIT_TO_REF"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PRE_COMMIT", "1")
    return monkeypatch


def refs(text="", cwd=None):
    sys.path.insert(0, str(GATEKEEPER))
    try:
        from _guard_common import pushed_refs
    finally:
        sys.path.remove(str(GATEKEEPER))
    return pushed_refs(text, cwd)


def test_pushed_refs_reads_the_pre_commit_environment(where, pre_commit_env):
    oid = git(where, "rev-parse", "HEAD")
    pre_commit_env.setenv("PRE_COMMIT_LOCAL_BRANCH", "refs/heads/pr")
    pre_commit_env.setenv("PRE_COMMIT_REMOTE_BRANCH", "refs/heads/dest")
    assert refs(cwd=where) == [("refs/heads/pr", oid, "refs/heads/dest")]  # resolved, no TO_REF
    pre_commit_env.setenv("PRE_COMMIT_TO_REF", "a" * 40)
    assert refs(cwd=where) == [("refs/heads/pr", "a" * 40, "refs/heads/dest")]
    pre_commit_env.delenv("PRE_COMMIT_REMOTE_BRANCH")
    assert refs(cwd=where)[0][2] == "refs/heads/pr"
    assert refs(f"refs/heads/x {oid} refs/heads/x {ZERO}\n", where) == [
        ("refs/heads/x", oid, "refs/heads/x")
    ]  # stdin rows win


def test_pushed_refs_skips_deletions_and_the_unresolvable(where, pre_commit_env):
    pre_commit_env.setenv("PRE_COMMIT_LOCAL_BRANCH", "refs/heads/pr")
    pre_commit_env.setenv("PRE_COMMIT_TO_REF", ZERO)
    assert refs(cwd=where) == []
    pre_commit_env.delenv("PRE_COMMIT_TO_REF")
    assert refs() == []  # no cwd to resolve in
    pre_commit_env.setenv("PRE_COMMIT_LOCAL_BRANCH", "refs/heads/nope")
    assert refs(cwd=where) == []
    pre_commit_env.setenv("PRE_COMMIT_LOCAL_BRANCH", "")
    assert refs(cwd=where) == []
    pre_commit_env.delenv("PRE_COMMIT")
    pre_commit_env.setenv("PRE_COMMIT_LOCAL_BRANCH", "refs/heads/pr")
    assert refs(cwd=where) == []  # not under pre-commit


def test_the_guards_resolve_a_new_branch_push_with_no_to_ref(where):
    """pre-commit sets no PRE_COMMIT_TO_REF on a new-branch push (older versions): the hook resolves the local branch."""
    merge_main(where)
    env = {"PRE_COMMIT": "1", "PRE_COMMIT_LOCAL_BRANCH": "refs/heads/pr"}
    env["PRE_COMMIT_REMOTE_BRANCH"] = "refs/heads/pr"
    code, err = run_hook(MERGE, where, "", env=env)
    assert code == 1 and "push_merge_guard: refused" in err
    assert run_hook(MERGE, where, "", env={**env, "PRE_COMMIT_LOCAL_BRANCH": ""})[0] == 0


def test_hold_guard_resolves_a_pre_commit_push_with_no_to_ref(held):
    held.set_state({"7": ["loop:hold"]})
    env = {"PRE_COMMIT": "1", "PRE_COMMIT_LOCAL_BRANCH": "refs/heads/pr"}
    assert held("", **env)[0] == 1
    assert held("", **{**env, "PRE_COMMIT_LOCAL_BRANCH": ""})[0] == 0


def test_a_deletion_under_pre_commit_is_skipped_even_with_a_to_ref(where, pre_commit_env):
    pre_commit_env.setenv("PRE_COMMIT_LOCAL_BRANCH", "")
    pre_commit_env.setenv("PRE_COMMIT_TO_REF", "a" * 40)
    assert refs(cwd=where) == []
