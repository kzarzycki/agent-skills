"""#4238: the push guards are the gatekeeper's, guards' Claude hooks run them, and the loop's guards leave
a developer's non-loop work alone: push_merge_guard skips a branch with no open PR into the base and a checkout whose
developer turned the loop off, poll_loop_guard skips that checkout too, while hold_guard and secret_env_guard stay
as they were."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from guards.tests.test_git_pre_push import (  # noqa: F401  (isolated_git is an autouse fixture)
    GATEKEEPER,
    HOLD,
    MERGE,
    PRE_COMMIT,
    commit,
    git,
    hook_entry,
    isolated_git,
    make_repo,
    merge_main,
    row,
    run_hook,
)

WRAPPERS = GATEKEEPER.parents[3] / "guards-hooks" / "hooks"
# one guard's hook at a time, so each test reads that guard's own answer; the dispatcher that runs them all for a Bash
# call answers as they do (#4288, guards-hooks/tests/test_hook_dispatcher.py)
COMMAND = 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/%s"'
# a gh that logs each call and answers from a state file, as the forge does: a PR list is the open PRs in `pulls`
# whose head branch (`-f head=<owner>:<branch>`) and base (`-f base=<ref>`) match the query, or `raw_pulls` verbatim
# for any PR list (a reply the guards must not trust); `fail` makes it exit 1, `garbage` prints no JSON; an issue or
# PR answers its labels, and its events one `labeled` by @boss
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
fields = dict(a.split("=", 1) for a in sys.argv[1:] if "=" in a and not a.startswith("repos/"))
if state.get("repo") and not path.startswith("repos/" + state["repo"] + "/"):
    state = {}  # another repo than the one the state describes: no PRs, no labels
if re.search(r"/pulls$", path):
    if state.get("fail_pulls"):
        sys.exit(1)
    if "raw_pulls" in state:
        print(json.dumps(state["raw_pulls"]))
        sys.exit(0)
    pulls = state.get("pulls", [])
    if "head" in fields:
        pulls = [p for p in pulls if p["head"]["ref"] == fields["head"].split(":", 1)[1]]
    if "base" in fields:
        pulls = [p for p in pulls if p["base"]["ref"] == fields["base"]]
    print(json.dumps(pulls))
elif path.endswith("/events"):
    print(json.dumps([{"event": "labeled", "label": {"name": "loop:hold"}, "actor": {"login": "boss"}}]))
else:
    n = path.rsplit("/", 1)[-1]
    print(json.dumps({"labels": [{"name": x} for x in state.get("labels", {}).get(n, [])]}))
"""


def pull(number=7, branch="pr", base="main", sha=None, labels=(), repo="acme/widgets"):
    """One open PR as `gh api .../pulls` lists it: head branch, head commit (None: one this checkout doesn't have),
    base, labels and the repo its head lives in."""
    return {
        "number": number,
        "body": "",
        "base": {"ref": base},
        "head": {"ref": branch, "sha": sha or "f" * 40, "repo": {"full_name": repo}},
        "labels": [{"name": name} for name in labels],
    }


OPEN_INTO_MAIN = [pull()]
LOOP_OFF = "# mine\n\nEngineering loop: off\n"  # the retired prose line (#4595): read by no guard
PUSH_OFF = "push_merge: off\n"
POLL_OFF = "poll_loop: off\n"


def switch_file(root, text, name="guards.local.yml"):
    """A guards settings file under ``root``/.agents."""
    (root / ".agents").mkdir(exist_ok=True)
    (root / ".agents" / name).write_text(text)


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


@pytest.fixture(scope="session")
def merged_templates(tmp_path_factory):
    """The two repos ``merged`` copies, built once a session: ``pr`` holding a clean merge of ``main``, in the main
    checkout or in a linked worktree of it."""
    built = {}
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
        mp.setenv("GIT_CONFIG_NOSYSTEM", "1")
        for kind in ("checkout", "worktree"):
            root = tmp_path_factory.mktemp(f"merged-{kind}")
            repo = make_repo(root)
            where = repo
            if kind == "worktree":
                git(repo, "checkout", "-q", "main")
                where = root / "wt"
                git(repo, "worktree", "add", "-q", str(where), "pr")
            merge_main(where)
            built[kind] = root
    return built


@pytest.fixture(scope="session")
def bare_template(tmp_path_factory):
    """An empty bare repository (default branch main), built once a session; a test copies it as its origin."""
    root = tmp_path_factory.mktemp("bare") / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(root)], check=True)
    return root


@pytest.fixture(scope="session")
def fresh_template(tmp_path_factory):
    """The repo ``fresh`` copies, built once a session: ``make_repo``'s ``pr`` one commit ahead of ``main``, no merge."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
        mp.setenv("GIT_CONFIG_NOSYSTEM", "1")
        return make_repo(tmp_path_factory.mktemp("fresh"))


@pytest.fixture
def fresh(fresh_template, tmp_path):
    """A copy of ``fresh_template`` of this test's own."""
    repo = tmp_path / "fresh" / "repo"
    shutil.copytree(fresh_template, repo, symlinks=True)
    return repo


@pytest.fixture(params=["checkout", "worktree"])
def merged(request, merged_templates, tmp_path):
    """A copy of a ``merged_templates`` repo of this test's own, its worktree link repaired to the copy."""
    root = tmp_path / "copy"
    shutil.copytree(merged_templates[request.param], root, symlinks=True)
    repo = root / "repo"
    where = repo
    if (
        request.param == "worktree"
    ):  # point the copy's two worktree links at each other, not at the template
        where = root / "wt"
        link = repo / ".git" / "worktrees" / "wt"
        (where / ".git").write_text(f"gitdir: {link}\n")
        (link / "gitdir").write_text(f"{where / '.git'}\n")
    checkout = Checkout(where)
    checkout.main = repo
    return checkout


# --- push_merge_guard --git-pre-push: the open-PR scope ---


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_a_branch_the_forge_says_has_no_open_pr_is_not_guarded(merged, forge):
    forge.set(pulls=[])
    assert run_hook(MERGE, merged, row(merged), env=forge.env) == (0, "")
    assert "pulls -f head=acme:pr -f state=open" in forge.asked()


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_a_branch_with_an_open_pr_into_the_base_is_still_refused(merged, forge):
    forge.set(pulls=OPEN_INTO_MAIN)
    code, err = run_hook(MERGE, merged, row(merged), env=forge.env)
    assert code == 1 and "push_merge_guard: refused" in err


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_an_open_pr_into_another_base_is_not_the_guards(merged, forge):
    forge.set(pulls=[pull(8, base="release")])
    assert run_hook(MERGE, merged, row(merged), env=forge.env)[0] == 0
    forge.set(pulls=[pull(8, base="release"), *OPEN_INTO_MAIN])
    assert run_hook(MERGE, merged, row(merged), env=forge.env)[0] == 1


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
@pytest.mark.parametrize(
    "state",
    [
        {"fail": True},  # gh refused or offline
        {"garbage": True},  # no JSON
        {"raw_pulls": {"message": "Not Found"}},  # no list
        {"raw_pulls": [{"number": 7}]},  # a PR whose base it can't read
        {"raw_pulls": ["?"]},  # an entry it can't read
        {"raw_pulls": [None]},
        {"raw_pulls": [{"number": 7, "base": None}]},
        {"raw_pulls": [{"number": 7, "base": "release"}]},  # a base that is no object
        {"raw_pulls": [{"number": 7, "base": {"ref": None}}]},
        {"raw_pulls": [{"number": 7, "base": {"ref": ""}}]},
        {"raw_pulls": [{"number": 7, "base": {"ref": 5}}]},
        {"raw_pulls": [{"number": 8, "base": {"ref": "release"}}, {"number": 7, "base": {}}]},
    ],
    ids=[
        "offline",
        "garbage",
        "not-a-list",
        "no-base",
        "unreadable-entry",
        "null-entry",
        "null-base",
        "string-base",
        "null-ref",
        "empty-ref",
        "number-ref",
        "one-good-one-bad",
    ],
)
def test_an_answer_the_guard_cannot_read_keeps_it_on(merged, forge, state):
    forge.set(**state)
    code, err = run_hook(MERGE, merged, row(merged), env=forge.env)
    assert code == 1 and "push_merge_guard: refused" in err
    code, err = claude("git push origin pr", merged, dict(forge.env))
    assert code == 2 and "push_merge_guard: refused" in err


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_a_missing_gh_keeps_it_on(merged):
    env = {"PATH": "/usr/bin:/bin"}  # no gh at all
    assert run_hook(MERGE, merged, row(merged), env=env)[0] == 1


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_a_repo_off_github_is_never_looked_up(merged, forge):
    url = "https://example.com/acme/widgets.git"
    git(merged, "remote", "set-url", "origin", url)
    forge.set(pulls=[])
    assert run_hook(MERGE, merged, row(merged), env=forge.env, url=url)[0] == 1
    assert forge.asked() == ""


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_a_clean_push_never_asks_the_forge(fresh, tmp_path, forge):
    """The PR lookup runs only once a push would be refused, so an allowed push never waits on the network."""
    repo = fresh
    assert run_hook(MERGE, repo, row(repo), env=forge.env)[0] == 0
    assert forge.asked() == ""


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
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


# --- the developer's switch for this guard (#4595) ---


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
@pytest.mark.parametrize("name", ["guards.local.yml", "guards.yml"])
def test_push_merge_switch_in_a_guards_file_skips_the_merge_guard(merged, forge, name):
    forge.set(pulls=OPEN_INTO_MAIN)
    # the main checkout's local file, which a linked worktree reads too; the repo's own file is in the worktree
    switch_file(merged.main if name == "guards.local.yml" else merged, PUSH_OFF, name)
    assert run_hook(MERGE, merged, row(merged), env=forge.env) == (0, "")
    assert forge.asked() == ""


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_other_words_in_a_local_file_keep_the_guard_on(merged, forge):
    forge.set(pulls=OPEN_INTO_MAIN)
    (merged.main / "CLAUDE.local.md").write_text(
        "Engineering loop: on\nI like the loop off on Fridays.\nEngineering loop: offline review\n"
    )
    assert run_hook(MERGE, merged, row(merged), env=forge.env)[0] == 1


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_the_retired_line_never_lifts_the_legacy_layout_refusal(tmp_path):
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


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_the_switches_leave_a_hold_in_force(merged, forge):
    """A hold is the owner's stop, not the loop's process: hold_guard reads only the label (#4238 leaves it as is)."""
    switch_file(merged.main, PUSH_OFF + POLL_OFF)
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    code, err = run_hook(HOLD, merged, row(merged), env=forge.env)
    assert code == 1 and "loop:hold" in err
    forge.set(pulls=OPEN_INTO_MAIN, labels={})
    assert run_hook(HOLD, merged, row(merged), env=forge.env)[0] == 0


# --- through the real pre-commit framework ---


def _pre_commit_env(forge: Forge, tmp_path: Path) -> dict[str, str]:
    env = {**os.environ, **forge.env, "PRE_COMMIT_HOME": str(tmp_path / "pc-home")}
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "LOOP_MERGE_MAIN", "PRE_COMMIT"):
        env.pop(name, None)
    return env


@pytest.fixture
def pc(merged, forge, tmp_path, bare_template):
    bare = tmp_path / "origin.git"
    shutil.copytree(bare_template, bare)
    git(merged, "config", f"url.{bare}.insteadOf", "git@github.com:acme/widgets.git")
    git(merged, "push", "-q", "origin", "main")
    (merged / ".pre-commit-config.yaml").write_text(
        "repos:\n  - repo: local\n    hooks:\n      - id: push-merge\n        name: push-merge\n"
        f"        entry: {hook_entry(MERGE)}\n        language: system\n        stages: [pre-push]\n"
        "        always_run: true\n        pass_filenames: false\n"
    )
    env = _pre_commit_env(forge, tmp_path)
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


# pre-commit installs and real pushes take a second or more each: slow, run by acceptance/4238 and `mise run test-slow`
@pytest.mark.slow
def test_pre_commit_lets_a_spike_branch_push_a_clean_base_merge(pc, forge):
    forge.set(pulls=[])
    assert pc()[0] == 0


# pre-commit installs and real pushes take a second or more each: slow, run by acceptance/4238 and `mise run test-slow`
@pytest.mark.slow
def test_pre_commit_still_refuses_it_on_a_pr_branch(pc, forge):
    forge.set(pulls=OPEN_INTO_MAIN)
    code, out = pc()
    assert code != 0 and "push_merge_guard: refused" in out


# --- guards' Claude hook commands, as Claude Code runs them, delegate to the gatekeeper's guards ---


def claude(command: str, cwd: Path, env: dict[str, str], plugin_root: Path = WRAPPERS.parent):
    payload = json.dumps({"tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": command}})
    done = subprocess.run(
        [
            "sh",
            "-c",
            COMMAND
            % {"push": "push_merge_guard.py", "hold": "hold_guard.py"}[env.pop("_guard", "push")],
        ],
        input=payload,
        capture_output=True,
        text=True,
        env={**os.environ, **env, "CLAUDE_PLUGIN_ROOT": str(plugin_root)},
        check=False,
    )
    return done.returncode, done.stderr


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_the_claude_hook_refuses_a_clean_base_merge_on_a_pr_branch(merged, forge):
    forge.set(pulls=OPEN_INTO_MAIN)
    code, err = claude("git push origin pr", merged, dict(forge.env))
    assert code == 2 and "push_merge_guard: refused" in err


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_the_claude_hook_lets_a_spike_branch_through(merged, forge):
    forge.set(pulls=[])
    assert claude("git push origin pr", merged, dict(forge.env)) == (0, "")
    assert "head=acme:pr" in forge.asked()


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_the_claude_hook_scopes_a_chained_merge_by_the_branch_it_checks_out(fresh, tmp_path, forge):
    repo = fresh
    git(repo, "checkout", "-q", "main")
    chained = "git checkout pr && git merge --no-edit main && git push"
    forge.set(pulls=OPEN_INTO_MAIN)
    code, err = claude(chained, repo, dict(forge.env))
    assert code == 2 and "merges the base into a PR branch" in err
    assert "head=acme:pr" in forge.asked()  # the branch checked out in the command, not main
    forge.set(pulls=[])
    assert claude(chained, repo, dict(forge.env))[0] == 0


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_a_chained_push_naming_its_destination_is_scoped_by_it(fresh, tmp_path, forge):
    """A refspec names the pushed branch, even from a worktree the command makes, whose own branch can't be read."""
    repo = fresh
    git(repo, "checkout", "-q", "main")
    wt = tmp_path / "named-wt"
    command = f"git worktree add {wt} pr && cd {wt} && git merge --no-edit main && git push origin HEAD:spike"
    forge.set(pulls=[])
    assert claude(command, repo, dict(forge.env)) == (0, "")
    assert "head=acme:spike -f" in forge.asked()


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_a_chained_merge_on_a_detached_commit_stays_guarded(fresh, tmp_path, forge):
    """A checkout of a commit, not a local branch, names no branch to look up, so the guard stays on."""
    repo = fresh
    sha = git(repo, "rev-parse", "pr")
    git(repo, "checkout", "-q", "main")
    forge.set(pulls=[])
    code, err = claude(
        f"git checkout -q {sha} && git merge --no-edit main && git push", repo, dict(forge.env)
    )
    assert code == 2 and "merges the base" in err
    assert forge.asked() == ""


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_a_forced_push_is_looked_up_by_the_bare_branch_name(merged, forge):
    forge.set(pulls=[])
    assert claude("git push origin +pr", merged, dict(forge.env)) == (0, "")
    assert "head=acme:pr -f" in forge.asked()


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_a_chained_merge_into_a_worktree_the_command_makes_stays_guarded(fresh, tmp_path, forge):
    repo = fresh
    git(repo, "checkout", "-q", "main")
    wt = tmp_path / "new-wt"
    # a detached worktree has no branch, so it stays fail-closed even when no open PR is found
    forge.set(pulls=[])
    detached = (
        f"git worktree add --detach {wt} pr && cd {wt} && git merge --no-edit main && git push"
    )
    code, err = claude(detached, repo, dict(forge.env))
    assert code == 2 and "merges the base" in err
    # a worktree checking out an existing local branch knows its branch name and scopes against the forge
    on_branch = f"git worktree add {wt} pr && cd {wt} && git merge --no-edit main && git push"
    assert claude(on_branch, repo, dict(forge.env)) == (0, "")
    forge.set(pulls=OPEN_INTO_MAIN)
    code2, err2 = claude(on_branch, repo, dict(forge.env))
    assert code2 == 2 and "merges the base" in err2


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_the_claude_hook_names_a_hold(merged, forge):
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    code, err = claude("git push origin pr", merged, {**forge.env, "_guard": "hold"})
    assert code == 2 and "#7 is held" in err


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
@pytest.mark.parametrize("script", ["push_merge_guard.py", "hold_guard.py"])
def test_a_wrapper_run_as_git_pre_push_is_the_gatekeepers_guard(merged, forge, script):
    """The wrapper keeps `--git-pre-push`, so a project wired to the hooks package's path keeps its guard."""
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    code, err = run_hook(WRAPPERS / script, merged, row(merged), env=forge.env)
    assert code == 1 and "refused" in err


# --- poll_loop_guard and the opt-out; secret_env_guard stays universal ---


def _heavy():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "poll_loop_guard_scope", WRAPPERS / "poll_loop_guard.py"
    )
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    return guard


HEAVY = _heavy()


def call(command: str, cwd: Path) -> dict:
    return {"tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": command}}


@pytest.fixture
def gated(tmp_path):
    repo = tmp_path / "gated"
    (repo / ".git").mkdir(parents=True)
    (repo / ".gatekeeper.yml").write_text("checks:\n  gate: mise run check\n")
    return repo


@pytest.mark.parametrize("name", ["guards.local.yml", "guards.yml"])
def test_poll_loop_switch_lets_a_poll_loop_through(gated, name):
    assert HEAVY.verdict(call("sleep 60", gated))[0] == 2
    switch_file(gated, POLL_OFF, name)
    assert HEAVY.verdict(call("sleep 60", gated)) == (0, "")


def test_poll_loop_switch_at_a_linked_worktrees_main_checkout_counts(gated, tmp_path):
    main = gated
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n")
    (wt / ".gatekeeper.yml").write_text("checks:\n  gate: mise run check\n")
    assert HEAVY.verdict(call("sleep 60", wt))[0] == 2
    switch_file(main, POLL_OFF)
    assert HEAVY.verdict(call("sleep 60", wt)) == (0, "")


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
    assert common.guard_off(tmp_path / "nowhere", "poll_loop") is False
    loose = tmp_path / "loose"  # no checkout: a switch file outside one turns nothing off
    loose.mkdir()
    switch_file(loose, POLL_OFF)
    assert common.guard_off(loose, "poll_loop") is False
    assert not hasattr(common, "loop_off")  # the prose line is read by no code (#4595)


def test_the_retired_line_keeps_the_legacy_layout_fail_closed(tmp_path):
    legacy = tmp_path / "legacy"
    (legacy / ".git").mkdir(parents=True)
    (legacy / "docs" / "agents").mkdir(parents=True)
    (legacy / "docs" / "agents" / "gatekeeper.md").write_text("# legacy\n")
    (legacy / "CLAUDE.local.md").write_text(LOOP_OFF)
    code, err = HEAVY.verdict(call("sleep 60", legacy))
    assert code == 2 and "docs/agents/gatekeeper.md" in err


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_the_secret_guard_ignores_both_switches(gated):
    switch_file(gated, PUSH_OFF + POLL_OFF)
    payload = json.dumps(call("env", gated))
    done = subprocess.run(
        [sys.executable, str(WRAPPERS / "secret_env_guard.py")],
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2 and "secret_env_guard" in done.stderr


def test_the_guards_skill_package_has_no_hook_and_the_gatekeeper_ships_no_guard():
    """#4756: guards ships its scripts to every target (git's pre-push hook), the gatekeeper none."""
    root = GATEKEEPER.parents[3]
    assert not (root / "guards" / "hooks").exists()
    assert not list((root / "gatekeeper" / "skills" / "gatekeeper" / "scripts").glob("*_guard*"))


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


@pytest.mark.slow  # a pre-commit install and real pushes
@pytest.mark.parametrize(
    "installed", [".agents/skills/guards/scripts", None], ids=["installed", "missing"]
)
def test_the_repos_own_pre_push_entries_run_the_gatekeepers_guards(
    merged, forge, tmp_path, installed, bare_template
):
    """This repo's `.pre-commit-config.yaml` runs the gatekeeper skill's guards from where the project installed it,
    through the real pre-commit; with no copy anywhere, a gated repo's push fails naming agent:sync (#246)."""
    import yaml

    hooks = _own_pre_push_hooks()
    assert [h["id"] for h in hooks] == ["push_merge_guard", "hold_guard"]
    assert all(
        "skills/guards/scripts/" in h["entry"] and "engineering-hooks" not in h["entry"]
        for h in hooks
    )
    if installed:
        shutil.copytree(
            GATEKEEPER, merged / installed, ignore=shutil.ignore_patterns("__pycache__")
        )
    (merged / ".pre-commit-config.yaml").write_text(
        yaml.safe_dump({"repos": [{"repo": "local", "hooks": hooks}]}, sort_keys=False)
    )
    bare = tmp_path / "origin.git"
    shutil.copytree(bare_template, bare)
    git(merged, "config", f"url.{bare}.insteadOf", "git@github.com:acme/widgets.git")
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
        else "found no guards skill holding push_merge_guard.py"
    )
    assert expected in done.stdout + done.stderr


# --- every destination of a push (verifier pass 1, F3), the opt-out as a line of its own (F4), the documented hook
# config (F2) ---


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_a_raw_pre_push_checks_every_row(merged, forge):
    """git's own hook sees every ref: a spike first never exempts the PR branch after it."""
    forge.set(pulls=[pull(labels=["loop:hold"])], labels={"7": ["loop:hold"]})
    oid = git(merged, "rev-parse", "HEAD")
    rows = f"refs/heads/pr {oid} refs/heads/aaa {'0' * 40}\n" + row(merged)
    code, err = run_hook(MERGE, merged, rows, env=forge.env)
    assert code == 1 and "push_merge_guard: refused" in err
    assert "head=acme:aaa" in forge.asked() and "head=acme:pr" in forge.asked()
    code, err = run_hook(HOLD, merged, rows, env=forge.env)
    assert code == 1 and "#7 is held" in err


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
@pytest.mark.parametrize(
    "command",
    [
        "git push origin HEAD:aaa HEAD:pr",
        "git push origin HEAD:pr HEAD:aaa",
        "git push -o ci.skip origin pr",
        "git push --push-option=ci.skip origin HEAD:aaa pr",
        "git push --all origin",
    ],
)
def test_the_claude_hook_guards_a_push_any_of_whose_destinations_is_a_pr(merged, forge, command):
    forge.set(pulls=OPEN_INTO_MAIN)
    code, err = claude(command, merged, dict(forge.env))
    assert code == 2 and "push_merge_guard: refused" in err
    assert "head=acme:origin" not in forge.asked() and "head=acme:ci.skip" not in forge.asked()


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_the_claude_hook_lets_a_push_to_spikes_alone_through(merged, forge):
    forge.set(pulls=OPEN_INTO_MAIN)
    assert claude("git push -o ci.skip origin HEAD:aaa HEAD:bbb", merged, dict(forge.env)) == (
        0,
        "",
    )
    assert "head=acme:aaa" in forge.asked() and "head=acme:bbb" in forge.asked()


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_a_chained_merge_pushed_to_a_spike_and_a_pr_is_refused(fresh, tmp_path, forge):
    repo = fresh
    git(repo, "checkout", "-q", "main")
    forge.set(pulls=OPEN_INTO_MAIN)
    chained = "git checkout pr && git merge --no-edit main && git push origin HEAD:aaa HEAD:pr"
    code, err = claude(chained, repo, dict(forge.env))
    assert code == 2 and "merges the base into a PR branch" in err
    assert claude(chained.replace("HEAD:pr", "HEAD:bbb"), repo, dict(forge.env)) == (0, "")


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
@pytest.mark.parametrize(
    "command", ["git push origin HEAD:aaa HEAD:pr", "git push -o ci.skip origin pr"]
)
def test_the_claude_hold_hook_checks_every_destination(merged, forge, command):
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    code, err = claude(command, merged, {**forge.env, "_guard": "hold"})
    assert code == 2 and "#7 is held" in err


QUOTED = "Engineering loop: on\nNever set `Engineering loop: off` in this checkout.\nNor write Engineering loop: off\n"


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_engineering_loop_off_refused_by_both_guards(merged, forge, tmp_path):
    """The prose line turns no guard off (#4595): each stays on, and the refusal adds one line naming both
    replacements and MIGRATING.md. A mention inside a sentence adds nothing."""
    forge.set(pulls=OPEN_INTO_MAIN)
    for text in (LOOP_OFF, "Engineering loop: on\n  Engineering loop: off  \n"):
        (merged.main / "AGENTS.local.md").write_text(text)
        code, err = run_hook(MERGE, merged, row(merged), env=forge.env)
        assert code == 1 and err.count("no longer read") == 1, err
        assert (
            "workflow.enabled" in err
            and "push_merge: off" in err
            and ".agents/guards.local.yml" in err
        )
        assert "MIGRATING.md" in err and "#4595" in err
        code, err = claude("git push origin pr", merged, dict(forge.env))
        assert code == 2 and "workflow.enabled" in err and "push_merge: off" in err
    gated = tmp_path / "gated"
    (gated / ".git").mkdir(parents=True)
    (gated / ".gatekeeper.yml").write_text("checks:\n  gate: mise run check\n")
    (gated / "CLAUDE.local.md").write_text(LOOP_OFF)
    code, err = HEAVY.verdict(call("sleep 60", gated))
    assert code == 2 and "workflow.enabled" in err and "poll_loop: off" in err
    assert "MIGRATING.md" in err and "#4595" in err


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_a_quoted_prose_line_adds_no_notice(merged, forge, tmp_path):
    (merged.main / "AGENTS.local.md").write_text(QUOTED)
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    code, err = run_hook(MERGE, merged, row(merged), env=forge.env)
    assert code == 1 and "no longer read" not in err
    assert claude("git push origin pr", merged, dict(forge.env))[0] == 2
    assert run_hook(HOLD, merged, row(merged), env=forge.env)[0] == 1
    gated = tmp_path / "gated"
    (gated / ".git").mkdir(parents=True)
    (gated / ".gatekeeper.yml").write_text("checks:\n  gate: mise run check\n")
    (gated / "CLAUDE.local.md").write_text(QUOTED)
    code, err = HEAVY.verdict(call("sleep 60", gated))
    assert code == 2 and "no longer read" not in err


@pytest.fixture
def pushed(merged, forge, tmp_path, bare_template):
    """``merged``'s ``pr`` (before its merge of ``main``) on a local bare origin as ``pr`` and ``aaa``, and a
    ``pre-commit install -t pre-push`` of this repo's own entries; call it with the hook ids to keep and the refspecs
    to push, it returns the exit code, the output and the remote's ``pr`` and ``aaa``."""
    import yaml

    bare = tmp_path / "origin.git"
    shutil.copytree(bare_template, bare)
    git(merged, "config", f"url.{bare}.insteadOf", "git@github.com:acme/widgets.git")
    git(merged, "push", "-q", "origin", "main", "HEAD^1:refs/heads/pr", "HEAD^1:refs/heads/aaa")
    shutil.copytree(GATEKEEPER, merged / ".agents/skills/guards/scripts")
    env = _pre_commit_env(forge, tmp_path)

    def push(ids, *refspecs):
        hooks = [h for h in _own_pre_push_hooks() if h["id"] in ids]
        (merged / ".pre-commit-config.yaml").write_text(
            yaml.safe_dump({"repos": [{"repo": "local", "hooks": hooks}]}, sort_keys=False)
        )
        subprocess.run(
            [*PRE_COMMIT, "install", "-t", "pre-push"],
            cwd=merged,
            env=env,
            check=True,
            capture_output=True,
        )
        done = subprocess.run(
            ["git", "-C", str(merged), "push", "origin", *refspecs],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        remote = {
            ref.rsplit("/", 1)[1]: oid
            for oid, ref in (
                line.split() for line in git(merged, "ls-remote", str(bare)).splitlines()
            )
            if ref.startswith("refs/heads/")
        }
        return done.returncode, done.stdout + done.stderr, remote

    push.tip = git(merged, "rev-parse", "HEAD^1")
    return push


# pre-commit installs and real pushes take a second or more each: slow, run by acceptance/4238 and `mise run test-slow`
@pytest.mark.slow
@pytest.mark.parametrize(
    ("guard", "labels", "says"),
    [
        ("push_merge_guard", [], "push_merge_guard: refused"),
        ("hold_guard", ["loop:hold"], "#7 is held"),
    ],
)
def test_pre_commit_refuses_a_spike_destination_beside_a_pr_branch(
    pushed, forge, guard, labels, says
):
    """pre-commit hands the hook only the first ref (aaa): the PR branch pushed beside it still stops the push."""
    forge.set(pulls=[pull(sha=pushed.tip, labels=labels)], labels={"7": labels})
    code, out, remote = pushed([guard], "HEAD:aaa", "HEAD:pr")
    assert code != 0 and says in out, out
    assert remote["pr"] == remote["aaa"] == pushed.tip  # neither moved


@pytest.mark.slow  # a pre-commit install and real pushes
def test_pre_commit_lets_a_spike_through_beside_prs_it_cannot_move(pushed, forge, merged):
    """An open PR into the base whose head the pushed commit does not descend from, or one from a fork, can't be
    moved by the push, so a spike's clean base merge goes through."""
    tree = git(merged, "rev-parse", "main^{tree}")
    unrelated = git(merged, "commit-tree", tree, "-p", "main", "-m", "elsewhere")
    forge.set(pulls=[pull(9, "other", sha=unrelated), pull(10, "forked", repo="someone/widgets")])
    code, out, remote = pushed(["push_merge_guard", "hold_guard"], "HEAD:aaa")
    assert code == 0, out
    assert remote["aaa"] == git(merged, "rev-parse", "HEAD")


@pytest.mark.slow  # runs pre-commit
def test_the_documented_hook_config_validates(tmp_path):
    """The Push guards section of the guards skill's SKILL.md shows a config pre-commit accepts, with both guards."""
    import re

    import yaml

    text = (GATEKEEPER.parent / "SKILL.md").read_text()
    section = text[text.index("## Push guards") :]
    example = re.search(r"```yaml\n(.*?)```", section, re.DOTALL)[1]
    ids = [h["id"] for repo in yaml.safe_load(example)["repos"] for h in repo["hooks"]]
    assert ids == ["push_merge_guard", "hold_guard"]
    (tmp_path / ".pre-commit-config.yaml").write_text(example)
    done = subprocess.run(
        [*PRE_COMMIT, "validate-config", ".pre-commit-config.yaml"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={**os.environ, "PRE_COMMIT_HOME": str(tmp_path / "pc-home")},
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr


# --- verifier pass 2: the exact refs of the push under pre-commit (F2, F3), every branch an all-branch push selects
# (F4), the pushed commits a hold reads (F5) ---


def _common():
    sys.path.insert(0, str(GATEKEEPER))
    try:
        import _guard_common
    finally:
        sys.path.remove(str(GATEKEEPER))
    return _guard_common


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["git", "push", "origin", "HEAD:aaa"], ["origin", "HEAD:aaa"]),
        (
            ["/usr/bin/git", "-C", "dir", "-c", "a=b", "--no-pager", "push", "-u", "origin"],
            ["-u", "origin"],
        ),
        (["git", "--git-dir", "x", "--work-tree", "y", "push"], []),
        (["git", "fetch", "origin"], None),
        (["python3", "push"], None),
        ([], None),
    ],
)
def test_the_git_push_a_hook_runs_under_is_read_from_its_argv(argv, expected):
    assert _common().git_push_args(argv) == expected


def install_pre_push(
    where: Path, tmp_path: Path, forge: Forge, ids: list[str], bare_template: Path
):
    """A local bare origin for ``where`` (main pushed) and a ``pre-commit install -t pre-push`` of this repo's own
    entries ``ids``, with the gatekeeper skill installed where they look; returns ``push(*args)`` -> (code, output,
    the remote's branches)."""
    import yaml

    bare = tmp_path / "origin.git"
    shutil.copytree(bare_template, bare)
    git(where, "config", f"url.{bare}.insteadOf", "git@github.com:acme/widgets.git")
    git(where, "push", "-q", "origin", "main")
    shutil.copytree(GATEKEEPER, where / ".agents/skills/guards/scripts")
    hooks = [h for h in _own_pre_push_hooks() if h["id"] in ids]
    (where / ".pre-commit-config.yaml").write_text(
        yaml.safe_dump({"repos": [{"repo": "local", "hooks": hooks}]}, sort_keys=False)
    )
    env = _pre_commit_env(forge, tmp_path)
    subprocess.run(
        [*PRE_COMMIT, "install", "-t", "pre-push"],
        cwd=where,
        env=env,
        check=True,
        capture_output=True,
    )

    def push(*args):
        done = subprocess.run(
            ["git", "-C", str(where), "push", "origin", *args],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        listed = git(where, "ls-remote", "--heads", str(bare)).splitlines()
        return (
            done.returncode,
            done.stdout + done.stderr,
            {r.split()[1].rsplit("/", 1)[1]: r.split()[0] for r in listed},
        )

    return push


# pre-commit installs and real pushes take a second or more each: slow, run by acceptance/4238 and `mise run test-slow`
@pytest.mark.slow
def test_pre_commit_lets_a_spike_stacked_on_a_held_pr_through(pushed, forge, merged):
    """F2: `aaa` (no PR) holds a clean base merge whose first parent is `pr`, an open, held PR: pushing `aaa` alone
    moves `aaa` only, so neither guard refuses it, and `pr` stays where it was."""
    forge.set(pulls=[pull(sha=pushed.tip, labels=["loop:hold"])], labels={"7": ["loop:hold"]})
    code, out, remote = pushed(["push_merge_guard", "hold_guard"], "HEAD:aaa")
    assert code == 0, out
    assert remote["aaa"] == git(merged, "rev-parse", "HEAD") and remote["pr"] == pushed.tip


@pytest.mark.slow  # pre-commit installs and real pushes
@pytest.mark.parametrize(
    ("guard", "labels", "says"),
    [
        ("push_merge_guard", [], "push_merge_guard: refused"),
        ("hold_guard", ["loop:hold"], "#7 is held"),
    ],
)
def test_pre_commit_sees_a_second_ref_with_its_own_tip(pushed, forge, merged, guard, labels, says):
    """F3: `spike:bbb HEAD:pr` sends two different commits; pre-commit exports only the first (a plain child of main),
    yet the clean merge, or the hold, on `pr` stops the push, and neither branch moves."""
    child = git(
        merged, "commit-tree", "-m", "spike", git(merged, "rev-parse", "main^{tree}"), "-p", "main"
    )
    git(merged, "branch", "spike", child)
    forge.set(pulls=[pull(sha=pushed.tip, labels=labels)], labels={"7": labels})
    code, out, remote = pushed([guard], "spike:bbb", "HEAD:pr")
    assert code != 0 and says in out, out
    assert remote["pr"] == pushed.tip and "bbb" not in remote


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize(
    "command",
    [
        "git push --all origin",
        "git push origin 'refs/heads/*:refs/heads/*'",
        "git push --mirror origin",
        "git push --branches origin",
    ],
)
def test_the_claude_hooks_judge_every_branch_an_all_branch_push_selects(merged, forge, command):
    """F4: the held, PR'd `pr` is among the branches `--all`, a `*` pattern or `--mirror` pushes."""
    git(merged.main, "branch", "-q", "spike", "main")
    git(merged, "checkout", "-q", "spike")  # pr is not checked out: only the option selects it
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    code, err = claude(command, merged, {**forge.env, "_guard": "hold"})
    assert code == 2 and "#7 is held" in err
    code, err = claude(command, merged, dict(forge.env))
    assert code == 2 and "push_merge_guard: refused" in err


@pytest.fixture
def issues(fresh, tmp_path, forge):
    """Two branches with no PR, `free` and `held`; only `held` adds a commit closing #8, which carries `loop:hold`."""
    repo = fresh
    git(repo, "checkout", "-q", "-b", "free", "main")
    commit(repo, "free.txt", "free\n")
    git(repo, "checkout", "-q", "-b", "held", "main")
    git(repo, "commit", "-q", "--allow-empty", "-m", "Build it\n\nCloses #8")
    forge.set(pulls=[], labels={"8": ["loop:hold"]})
    return repo


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize(
    ("checked_out", "pushed_branch", "refused"), [("free", "held", True), ("held", "free", False)]
)
def test_a_hold_reads_the_commits_pushed_not_the_checked_out_ones(
    issues, forge, checked_out, pushed_branch, refused
):
    """F5: the issue a pushed commit closes holds the push, whichever branch is checked out, in git's hook and the
    Claude hook."""
    git(issues, "checkout", "-q", checked_out)
    oid = git(issues, "rev-parse", pushed_branch)
    rows = f"refs/heads/{pushed_branch} {oid} refs/heads/{pushed_branch} {'0' * 40}\n"
    code, err = run_hook(HOLD, issues, rows, env=forge.env)
    assert (code == 1) is refused and (("#8 is held" in err) is refused), err
    code, err = claude(f"git push origin {pushed_branch}", issues, {**forge.env, "_guard": "hold"})
    assert (code == 2) is refused, err
    code, err = run_hook(
        HOLD, issues, rows, env=forge.env, flag="--pre-push"
    )  # the older hook mode
    assert (code == 1) is refused, err


@pytest.mark.slow  # pre-commit installs and real pushes
@pytest.mark.parametrize(
    ("checked_out", "pushed_branch", "refused"), [("free", "held", True), ("held", "free", False)]
)
def test_pre_commit_holds_the_push_of_a_held_issues_commit(
    issues, forge, tmp_path, checked_out, pushed_branch, refused, bare_template
):
    push = install_pre_push(issues, tmp_path, forge, ["hold_guard"], bare_template)
    git(issues, "checkout", "-q", checked_out)
    code, out, remote = push(pushed_branch)
    assert (code != 0) is refused, out
    assert (pushed_branch in remote) is not refused


@pytest.mark.slow  # spawns git for each resolution
def test_a_push_resolves_to_the_rows_git_sends(merged, forge):
    """resolve_push_targets: the refs git's own pre-push rows name, for the forms a push takes."""
    common = _common()
    where = Path(merged)
    head = git(where, "rev-parse", "HEAD")
    main = git(where, "rev-parse", "main")
    resolve = common.resolve_push_targets
    assert resolve(["origin", "HEAD:aaa", "main:bbb"], where) == [
        ("refs/heads/pr", head, "refs/heads/aaa"),
        ("refs/heads/main", main, "refs/heads/bbb"),
    ]
    assert resolve(["origin", "x:HEAD"], where) == [("refs/heads/x", "", "")]
    assert resolve(["origin", "HEAD"], where) == [("refs/heads/pr", head, "refs/heads/pr")]
    assert resolve(["origin", "+pr", "refs/heads/main:refs/heads/y"], where) == [
        ("refs/heads/pr", head, "refs/heads/pr"),
        ("refs/heads/main", main, "refs/heads/y"),
    ]
    assert resolve(["--delete", "origin", "pr"], where) == []
    assert resolve(["origin", ":gone", "main:refs/tags/v1"], where) == []  # a deletion, a tag
    # a cached remote-tracking tip proves nothing of the remote: origin/main's row stays (F3)
    assert resolve(["origin", "main"], where) == [("refs/heads/main", main, "refs/heads/main")]
    # a tag may update a branch; a tag's short name pushes the tag (F4)
    git(where, "tag", "tip", "HEAD")
    assert resolve(["origin", "refs/tags/tip:refs/heads/pr"], where) == [
        ("refs/tags/tip", head, "refs/heads/pr")
    ]
    assert resolve(["origin", "tip"], where) == []
    assert resolve(["origin", "--tags"], where) == []  # the tags alone, no branch (F7)
    assert resolve(["origin", "--tags", "pr"], where) == [("refs/heads/pr", head, "refs/heads/pr")]
    for every in ("--all", "--branches", "--mirror"):
        assert {r[2] for r in resolve([every, "origin"], where)} == {
            "refs/heads/main",
            "refs/heads/pr",
        }
    assert {r[2] for r in resolve(["origin", "refs/heads/p*:refs/heads/q*"], where)} == {
        "refs/heads/qr"
    }
    assert resolve(["origin", "x*:y*"], where) == []  # a pattern matching no branch
    assert resolve(["--repo=origin", "HEAD:zzz"], where) == [
        ("refs/heads/pr", head, "refs/heads/zzz")
    ]
    assert resolve(["--repo", "origin", "HEAD:zzz"], where) == [
        ("refs/heads/pr", head, "refs/heads/zzz")
    ]
    assert resolve(["-o", "ci.skip", "--push-option", "a", "origin", "HEAD:aaa"], where) == [
        ("refs/heads/pr", head, "refs/heads/aaa")
    ]
    assert resolve(["origin", "--", "pr"], where) == [("refs/heads/pr", head, "refs/heads/pr")]
    # a command that switched first: HEAD is the branch it moved to, by name and by commit (F6)
    assert resolve(["origin", "HEAD"], where, ("main", "refs/heads/main")) == [
        ("refs/heads/main", main, "refs/heads/main")
    ]
    assert resolve(["origin", "HEAD"], where, (None, main)) == [("HEAD", main, "")]
    # the matching refspec `:` (and `+:`) sends each branch the remote has by name, never deletes (F2)
    git(where, "branch", "solo", "pr")  # no remote-tracking branch: not matched
    assert (
        resolve(["origin", ":"], where)
        == resolve(["origin", "+:"], where)
        == [("refs/heads/main", main, "refs/heads/main")]
    )
    assert resolve(["origin"], where) is None  # push.default decides: the checked-out branch
    git(where, "config", "push.default", "nothing")
    assert resolve(["origin"], where) == []
    git(where, "config", "push.default", "matching")
    git(where, "update-ref", "refs/remotes/origin/pr", main)
    assert resolve(["origin"], where) == [
        ("refs/heads/main", main, "refs/heads/main"),
        ("refs/heads/pr", head, "refs/heads/pr"),
    ]
    # push.default=upstream sends the branch to its configured merge ref, whatever its own name (F5)
    git(where, "config", "push.default", "upstream")
    git(where, "config", "branch.pr.merge", "refs/heads/review")
    assert resolve(["origin"], where) == [("refs/heads/pr", head, "refs/heads/review")]
    git(where, "config", "--unset", "branch.pr.merge")
    assert resolve(["origin"], where) == [("refs/heads/pr", head, "")]
    git(where, "config", "--add", "remote.origin.push", "HEAD:refs/heads/ccc")
    assert resolve(["origin"], where) == [("refs/heads/pr", head, "refs/heads/ccc")]
    git(where, "config", "--replace-all", "remote.origin.push", ":")
    assert resolve(["origin"], where) == [
        ("refs/heads/main", main, "refs/heads/main"),
        ("refs/heads/pr", head, "refs/heads/pr"),
    ]


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize(
    ("command", "refused"),
    [("git push origin HEAD:refs/for/main", False), ("git push origin HEAD:HEAD", True)],
)
def test_a_destination_outside_the_branches_is_judged_by_what_it_is(
    merged, forge, command, refused
):
    """A review ref (refs/for/main) is no branch and no PR's; a destination it can't name (HEAD:HEAD) stays guarded,
    whatever the forge says of the branches. The review ref passes with the forge offline: it is never looked up."""
    forge.set(pulls=[])
    code, err = claude(command, merged, dict(forge.env) if refused else {})
    assert (code == 2) is refused, err


@pytest.mark.slow  # spawns git for each resolution
def test_recovered_rows_belong_to_the_push_pre_commit_exported(merged, monkeypatch):
    """The ancestor `git push` is this hook's only when its rows include the ref pre-commit exported; else the
    exported ref alone stands."""
    common = _common()
    where = Path(merged)
    head = git(where, "rev-parse", "HEAD")
    exported = ("refs/heads/pr", head, "refs/heads/aaa")
    monkeypatch.setattr(
        common, "ancestor_push_call", lambda: ([], ["origin", "HEAD:aaa", "HEAD:pr"])
    )
    assert common.recovered_rows(where, exported) == [
        ("refs/heads/pr", head, "refs/heads/aaa"),
        ("refs/heads/pr", head, "refs/heads/pr"),
    ]
    monkeypatch.setattr(common, "ancestor_push_call", lambda: ([], ["origin", "HEAD:zzz"]))
    assert common.recovered_rows(where, exported) is None
    monkeypatch.setattr(common, "ancestor_push_call", lambda: None)
    assert common.recovered_rows(where, exported) is None


# --- verifier pass 3: the matching refspec (F2), no stale-cache skip (F3), tags (F4), push.default=upstream and
# remote.<r>.push (F5), a switch before the push (F6) ---

HELD = {"labels": {"7": ["loop:hold"]}}


def _both(forge, pulls):
    """Each guard with the forge answering ``pulls`` (held for the hold guard): ``[(guard, env)]``."""
    forge.set(pulls=pulls, **HELD)
    return [("push", dict(forge.env)), ("hold", {**forge.env, "_guard": "hold"})]


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize(
    ("setup", "command"),
    [
        ([], "git push origin :"),  # F2: the matching refspec
        ([], "git push origin +:"),
        ([("config", "remote.origin.push", ":")], "git push origin"),
        (
            [("update-ref", "refs/remotes/origin/pr", "HEAD")],
            "git push origin aaa HEAD:pr",
        ),  # F3: a stale cache
        (
            [("tag", "tip", "HEAD")],
            "git push origin aaa refs/tags/tip:refs/heads/pr",
        ),  # F4: a tag updates pr
    ],
    ids=["matching", "forced-matching", "configured-matching", "stale-tracking", "tag-source"],
)
def test_the_claude_hooks_judge_every_ref_git_sends(merged, forge, setup, command):
    """aaa (no PR) and pr (an open, held PR) both hold the clean base merge; whatever spells the push, pr's row is
    judged."""
    git(merged, "branch", "aaa", "HEAD")
    git(merged, "update-ref", "refs/remotes/origin/aaa", "HEAD^1")
    git(merged, "update-ref", "refs/remotes/origin/pr", "HEAD^1")
    for step in setup:
        git(merged, *step)
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude(command, merged, env)
        assert (
            code == 2 and ("#7 is held" if guard == "hold" else "push_merge_guard: refused") in err
        ), (guard, err)


@pytest.mark.slow  # pre-commit installs and real pushes
@pytest.mark.parametrize(
    ("setup", "refspecs"),
    [
        ([], [":"]),
        ([], ["+:"]),
        ([("config", "remote.origin.push", ":")], []),
        ([("update-ref", "refs/remotes/origin/pr", "HEAD")], ["aaa", "HEAD:pr"]),
        ([("tag", "tip", "HEAD")], ["aaa", "refs/tags/tip:refs/heads/pr"]),
    ],
    ids=["matching", "forced-matching", "configured-matching", "stale-tracking", "tag-source"],
)
@pytest.mark.parametrize("guard", ["push_merge_guard", "hold_guard"])
def test_pre_commit_judges_every_ref_git_sends(pushed, forge, merged, setup, refspecs, guard):
    git(merged, "branch", "aaa", "HEAD")
    for step in setup:
        git(merged, *step)
    labels = ["loop:hold"] if guard == "hold_guard" else []
    forge.set(pulls=[pull(sha=pushed.tip, labels=labels)], labels={"7": labels})
    code, out, remote = pushed([guard], *refspecs)
    assert code != 0, out
    assert remote["pr"] == pushed.tip and remote["aaa"] == pushed.tip  # nothing moved


@pytest.mark.slow  # spawns git and the guard; pre-commit installs and a real push
def test_a_push_to_a_tag_holds_nothing(pushed, forge, merged):
    """F4: `pr:refs/tags/v1` updates a tag, not the held branch pr."""
    forge.set(pulls=OPEN_INTO_MAIN, **HELD)
    assert claude("git push origin pr:refs/tags/v1", merged, {**forge.env, "_guard": "hold"}) == (
        0,
        "",
    )
    code, out, _remote = pushed(["hold_guard"], "pr:refs/tags/v1")
    assert code == 0, out


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize(
    "config",
    [
        [("push.default", "upstream")],
        [("push.default", "simple"), ("remote.origin.push", "HEAD:refs/heads/pr")],
    ],
    ids=["upstream", "remote-push"],
)
def test_a_bare_push_is_judged_by_where_git_sends_it(merged, forge, config):
    """F5: local `spike` tracks origin's `pr`; a bare `git push origin` updates pr, and so does one chained after a
    merge of the base (which the merge guard judges by name, the commit not existing yet)."""
    git(merged, "checkout", "-q", "-b", "spike", "HEAD^1")
    git(merged, "config", "branch.spike.remote", "origin")
    git(merged, "config", "branch.spike.merge", "refs/heads/pr")
    for key, value in config:
        git(merged, "config", key, value)
    for command in (
        "git merge --no-edit main && git push origin",
        "git merge --no-edit main && git push",
    ):
        for guard, env in _both(forge, OPEN_INTO_MAIN):
            code, err = claude(command, merged, env)
            assert code == 2, (guard, command, err)
    git(merged, "merge", "-q", "--no-edit", "main")
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude("git push origin", merged, env)
        assert code == 2, (guard, err)
        assert "head=acme:pr" in forge.asked() and "head=acme:spike" not in forge.asked()


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize("switch", ["git switch pr", "git checkout pr", "git -C . switch pr"])
def test_a_switch_before_the_push_moves_the_head_it_sends(merged, forge, switch):
    """F6: from a checkout of main, `git switch pr && git push origin HEAD` sends pr's clean base merge to pr."""
    git(merged, "checkout", "-q", "--detach", "main")
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude(f"{switch} && git push origin HEAD", merged, env)
        assert (
            code == 2 and ("#7 is held" if guard == "hold" else "push_merge_guard: refused") in err
        ), (guard, err)


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize(
    ("destination", "online", "refused"),
    [("HEAD:HEAD", True, True), ("HEAD:refs/for/main", False, False)],
    ids=["unnameable", "review-ref"],
)
def test_a_chained_merge_is_judged_by_what_its_destination_is(
    fresh, forge, destination, online, refused
):
    """After a merge of the base in the same command, a destination it can't name stays guarded whatever the forge
    says of the branches, and a review ref (no branch) is never looked up, the forge offline."""
    forge.set(pulls=[])
    command = f"git merge --no-edit main && git push origin {destination}"
    code, err = claude(command, fresh, dict(forge.env) if online else {})
    assert (code == 2) is refused, err


# --- verifier pass 4: the remote a push goes to (F2), a branch the command creates (F3), a pending merge belongs to
# its branch (F4), git's own answer for the refs a push updates (F5, F6, F7), one base lookup per run (F9) ---


@pytest.mark.slow  # spawns git and the guards; pre-commit installs and a real push
def test_a_push_to_a_forks_upstream_is_judged_by_upstream(merged, forge, tmp_path, bare_template):
    """F2: origin is a fork (me/widgets); `git push upstream pr` goes to the project (acme/widgets), whose open, held
    PR pr is the one asked about."""
    bare = tmp_path / "upstream.git"
    shutil.copytree(bare_template, bare)
    git(merged, "remote", "set-url", "origin", "git@github.com:me/widgets.git")
    git(merged, "remote", "add", "upstream", "git@github.com:acme/widgets.git")
    git(merged, "config", f"url.{bare}.insteadOf", "git@github.com:acme/widgets.git")
    git(merged, "push", "-q", "--no-verify", "upstream", "main", "HEAD^1:refs/heads/pr")
    forge.set(pulls=OPEN_INTO_MAIN, repo="acme/widgets", **HELD)
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        forge.set(pulls=OPEN_INTO_MAIN, repo="acme/widgets", **HELD)
        code, err = claude("git push upstream pr", merged, env)
        assert code == 2, (guard, err)
        assert "repos/acme/widgets/" in forge.asked() and "repos/me/widgets/" not in forge.asked()
    import yaml

    shutil.copytree(GATEKEEPER, merged / ".agents/skills/guards/scripts")
    (merged / ".pre-commit-config.yaml").write_text(
        yaml.safe_dump(
            {"repos": [{"repo": "local", "hooks": _own_pre_push_hooks()}]}, sort_keys=False
        )
    )
    env = {**os.environ, **forge.env, "PRE_COMMIT_HOME": str(tmp_path / "pc-home")}
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "LOOP_MERGE_MAIN", "PRE_COMMIT"):
        env.pop(name, None)
    subprocess.run(
        [*PRE_COMMIT, "install", "-t", "pre-push"],
        cwd=merged,
        env=env,
        check=True,
        capture_output=True,
    )
    forge.set(pulls=OPEN_INTO_MAIN, repo="acme/widgets", **HELD)
    done = subprocess.run(
        ["git", "-C", str(merged), "push", "upstream", "pr"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    out = done.stdout + done.stderr
    assert done.returncode != 0 and "push_merge_guard: refused" in out and "#7 is held" in out, out
    assert git(merged, "ls-remote", str(bare), "refs/heads/pr").split()[0] == git(
        merged, "rev-parse", "HEAD^1"
    )


@pytest.mark.slow  # spawns git and the guards
@pytest.mark.parametrize(
    "create",
    [
        "git switch -c new",
        "git checkout -b new",
        "git switch --create new HEAD",
        "git checkout -B new pr",
    ],
)
def test_a_branch_the_command_creates_is_its_own_destination(merged, forge, create):
    """F3: on the held PR's clean base merge, a new branch pushed as HEAD is a spike with no PR and no held issue."""
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        assert claude(f"{create} && git push -u origin HEAD", merged, env) == (0, ""), guard
        assert "head=acme:new" in forge.asked() or guard == "hold"


@pytest.mark.slow  # spawns git and the guard
def test_a_pending_merge_is_judged_on_the_branch_it_lands_on(fresh, forge):
    """F4: on spike, a merge of the base lands on spike; pushing `ordinary` (an open PR whose own tip is no merge)
    sends ordinary's tip, while `HEAD:ordinary` sends the merge."""
    git(fresh, "checkout", "-q", "-b", "spike", "pr")
    git(fresh, "branch", "ordinary", "pr")
    forge.set(pulls=[pull(branch="ordinary")])
    assert claude(
        "git merge --no-edit origin/main && git push origin ordinary", fresh, dict(forge.env)
    ) == (0, "")
    code, err = claude(
        "git merge --no-edit origin/main && git push origin HEAD:ordinary", fresh, dict(forge.env)
    )
    assert code == 2 and "merges the base into a PR branch" in err


@pytest.mark.slow  # spawns git and the guards; pre-commit installs and real pushes
@pytest.mark.parametrize(
    ("config", "refspecs"),
    [
        ([], [":"]),
        ([], ["+:"]),
        ([("push.default", "matching")], []),
        ([("remote.origin.push", ":")], []),
    ],
    ids=["matching", "forced-matching", "default-matching", "configured-matching"],
)
def test_a_matching_push_reaches_branches_the_clone_never_tracked(
    pushed, forge, merged, config, refspecs
):
    """F5: the remote has pr, which this clone has no remote-tracking branch for; git's own matching still sends it."""
    git(merged, "branch", "aaa", "HEAD")
    git(merged, "update-ref", "-d", "refs/remotes/origin/pr")
    for key, value in config:
        git(merged, "config", key, value)
    command = " ".join(["git push origin", *(f"'{r}'" for r in refspecs)])
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude(command, merged, env)
        assert code == 2, (guard, err)
    forge.set(pulls=[pull(sha=pushed.tip, labels=["loop:hold"])], **HELD)
    code, out, remote = pushed(["push_merge_guard", "hold_guard"], *refspecs)
    assert code != 0, out
    assert remote["pr"] == pushed.tip  # pr did not move


@pytest.mark.slow  # spawns git and the guards; pre-commit installs and a real push
def test_an_all_branch_push_passes_over_an_unchanged_held_pr(pushed, forge, merged):
    """F6: the remote's pr already holds the local merge; `--all` only moves the spike aaa, so neither guard
    refuses."""
    git(merged, "push", "-q", "--no-verify", "origin", "HEAD:pr")
    child = git(
        merged,
        "commit-tree",
        "-m",
        "spike work",
        git(merged, "rev-parse", "HEAD^1^{tree}"),
        "-p",
        "HEAD^1",
    )
    git(merged, "branch", "aaa", child)
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        assert claude("git push --all origin", merged, env) == (0, ""), guard
    forge.set(pulls=[pull(sha=git(merged, "rev-parse", "HEAD"), labels=["loop:hold"])], **HELD)
    code, out, remote = pushed(["push_merge_guard", "hold_guard"], "--all")
    assert code == 0, out
    assert remote["aaa"] == child


@pytest.mark.slow  # spawns git and the guards
def test_a_tags_push_sends_no_branch(pushed, forge, merged):
    """F7: from the held PR's clean merge, `--tags` publishes the tags alone; naming pr beside it sends pr."""
    git(merged, "tag", "v1", "HEAD")
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        assert claude("git push origin --tags", merged, env) == (0, ""), guard
        assert claude("git push origin --tags pr", merged, env)[0] == 2, guard


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize("script", ["push_merge_guard.py", "hold_guard.py"])
def test_one_guard_run_asks_the_remote_for_its_default_branch_once(merged, forge, tmp_path, script):
    """F9: a guard run caches ``base_ref`` so it asks the remote for its default branch at most once (and
    ``hold_guard`` skips ``ls-remote`` altogether when an open PR already exists)."""
    real = shutil.which("git")
    spy = tmp_path / "spy"
    spy.mkdir()
    log = tmp_path / "git.log"
    (spy / "git").write_text(f'#!/bin/sh\necho "$*" >> {log}\nexec {real} "$@"\n')
    (spy / "git").chmod(0o755)
    forge.set(pulls=OPEN_INTO_MAIN, **HELD)
    env = {**forge.env, "PATH": f"{spy}:{forge.env['PATH']}"}
    code, err = run_hook(GATEKEEPER / script, merged, row(merged), env=env)
    assert code == 1, err
    asked = [line for line in log.read_text().splitlines() if "ls-remote" in line]
    if script == "push_merge_guard.py":
        assert len(asked) == 1, asked
    else:
        assert asked == [], asked
        # With no open PR across two pushed branches, hold_guard calls base_ref twice but queries ls-remote once
        log.write_text("")
        forge.set(pulls=[])
        two_rows = row(merged, "refs/heads/pr") + row(merged, "refs/heads/other")
        assert run_hook(GATEKEEPER / script, merged, two_rows, env=env) == (0, "")
        asked = [line for line in log.read_text().splitlines() if "ls-remote" in line]
        assert len(asked) == 1, asked


def _github_upstream(repo: Path, bare: Path) -> None:
    """``upstream`` named by its GitHub URL (acme/widgets), which git reaches through the local ``bare`` (insteadOf), so
    the remote answers ``ls-remote`` and pushes while the guards still read which GitHub repo it is."""
    url = "git@github.com:acme/widgets.git"
    git(repo, "remote", "add", "upstream", url)
    git(repo, "config", f"url.{bare}.insteadOf", url)


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize("tracked_by", ["upstream", "origin"])
def test_the_base_is_the_default_branch_of_the_remote_pushed_to(
    fresh, forge, tmp_path, bare_template, tracked_by
):
    """upstream's default branch is trunk, one commit ahead of origin's main, and pr merges trunk cleanly: judged on
    upstream (ls-remote asked there, its tracking branch, else origin's of that name), the merge is refused; judged on
    origin's main it would be no base merge at all."""
    bare = tmp_path / "upstream.git"
    shutil.copytree(bare_template, bare)
    # origin is a fork whose URL nothing reaches
    git(fresh, "remote", "set-url", "origin", "git@github.com:me/widgets.git")
    _github_upstream(fresh, bare)
    trunk = git(
        fresh,
        "commit-tree",
        "-m",
        "upstream only",
        git(fresh, "rev-parse", "main^{tree}"),
        "-p",
        "main",
    )
    git(
        fresh,
        "push",
        "-q",
        "--no-verify",
        "upstream",
        f"{trunk}:refs/heads/trunk",
        "pr:refs/heads/pr",
    )
    subprocess.run(
        ["git", "--git-dir", str(bare), "symbolic-ref", "HEAD", "refs/heads/trunk"], check=True
    )
    git(fresh, "merge", "-q", "--no-edit", trunk)
    git(fresh, "update-ref", "-d", "refs/remotes/upstream/pr")
    if tracked_by == "origin":
        git(fresh, "update-ref", "-d", "refs/remotes/upstream/trunk")
        git(fresh, "update-ref", "refs/remotes/origin/trunk", trunk)
    forge.set(pulls=[pull(base="trunk")], repo="acme/widgets")
    code, err = claude("git push upstream pr", fresh, dict(forge.env))
    assert code == 2 and "push_merge_guard: refused" in err, err


@pytest.mark.slow  # spawns git and the guard
def test_a_hold_reads_the_commits_new_to_the_remote_pushed_to(
    fresh, forge, tmp_path, bare_template
):
    """origin's main already has the commit closing held #8; upstream's trunk does not, so pushing it there is held."""
    bare = tmp_path / "upstream.git"
    shutil.copytree(bare_template, bare)
    _github_upstream(fresh, bare)
    git(fresh, "push", "-q", "--no-verify", "upstream", "main:refs/heads/trunk")
    subprocess.run(
        ["git", "--git-dir", str(bare), "symbolic-ref", "HEAD", "refs/heads/trunk"], check=True
    )
    closes = git(
        fresh,
        "commit-tree",
        "-m",
        "Build it\n\nCloses #8",
        git(fresh, "rev-parse", "main^{tree}"),
        "-p",
        "main",
    )
    git(fresh, "branch", "held", closes)
    git(fresh, "update-ref", "refs/remotes/origin/main", closes)
    forge.set(pulls=[], labels={"8": ["loop:hold"]}, repo="acme/widgets")
    code, err = claude("git push upstream held", fresh, {**forge.env, "_guard": "hold"})
    assert code == 2 and "#8 is held" in err, err


@pytest.mark.slow  # spawns git and the guards
def test_a_push_to_a_url_is_judged_by_that_urls_repo(merged, forge):
    """`git push <GitHub URL> <ref>` names the repo itself: its held PR holds the push, and a spike there passes."""
    forge.set(pulls=OPEN_INTO_MAIN, repo="acme/widgets", **HELD)
    git(merged, "remote", "set-url", "origin", "git@github.com:me/widgets.git")
    code, err = claude(
        "git push git@github.com:acme/widgets.git pr", merged, {**forge.env, "_guard": "hold"}
    )
    assert code == 2 and "#7 is held" in err, err
    assert claude(
        "git push git@github.com:acme/widgets.git HEAD:spike", merged, dict(forge.env)
    ) == (0, "")


@pytest.mark.slow  # spawns git and the guard
def test_a_branch_created_at_a_start_point_sends_that_commit(merged, forge):
    """`checkout -B new main` puts new at main, no merge, even with an open PR on new."""
    forge.set(pulls=[pull(branch="new")])
    assert claude("git checkout -B new main && git push origin HEAD", merged, dict(forge.env)) == (
        0,
        "",
    )


@pytest.mark.slow  # spawns git and the guard
def test_a_merge_on_a_branch_the_command_created_is_pending_there(fresh, forge):
    """`checkout -b new pr && git merge origin/main` merges the base into new: pushing it to new's open PR is
    refused."""
    forge.set(pulls=[pull(branch="new")])
    command = "git checkout -b new pr && git merge --no-edit origin/main && git push origin HEAD"
    code, err = claude(command, fresh, dict(forge.env))
    assert code == 2 and "merges the base into a PR branch" in err, err


@pytest.mark.slow  # spawns git and the guard
def test_a_pending_merge_elsewhere_leaves_another_clean_merge_refused(fresh, forge):
    """`done` already holds a clean base merge and an open PR; merging on spike and pushing done refuses done's own
    tip."""
    git(fresh, "checkout", "-q", "-b", "done", "pr")
    git(fresh, "merge", "-q", "--no-edit", "main")
    git(fresh, "checkout", "-q", "-b", "spike", "pr")
    forge.set(pulls=[pull(branch="done")])
    code, err = claude(
        "git merge --no-edit origin/main && git push origin done", fresh, dict(forge.env)
    )
    assert code == 2 and "push_merge_guard: refused" in err, err


@pytest.mark.slow  # spawns git and the guard
def test_a_forced_update_git_reports_is_judged(pushed, forge, merged):
    """git's dry run marks a non-fast-forward `+HEAD:pr` as a forced update (`+`): it is one of the push's rows."""
    other = git(
        merged,
        "commit-tree",
        "-m",
        "elsewhere",
        git(merged, "rev-parse", "main^{tree}"),
        "-p",
        "main",
    )
    git(merged, "push", "-q", "-f", "--no-verify", "origin", f"{other}:refs/heads/pr")
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude("git push origin +HEAD:pr", merged, env)
        assert code == 2, (guard, err)


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize("script", ["push_merge_guard.py", "hold_guard.py"])
def test_git_s_own_hook_judges_the_remote_it_names(merged, forge, tmp_path, bare_template, script):
    """git hands its pre-push hook `<remote> <url>`: with origin a fork, `upstream` is the repo whose PR is asked."""
    git(merged, "remote", "set-url", "origin", "git@github.com:me/widgets.git")
    _github_upstream(merged, bare_template)
    forge.set(pulls=OPEN_INTO_MAIN, repo="acme/widgets", **HELD)
    done = subprocess.run(
        [
            sys.executable,
            str(GATEKEEPER / script),
            "--git-pre-push",
            "upstream",
            "git@github.com:acme/widgets.git",
        ],
        input=row(merged),
        capture_output=True,
        text=True,
        cwd=merged,
        env={**os.environ, **forge.env},
        check=False,
    )
    assert done.returncode == 1 and "refused" in done.stderr, done.stderr
    assert "repos/acme/widgets/" in forge.asked() and "repos/me/widgets/" not in forge.asked()


# --- verifier pass 5: the probe's arguments, the push URL, when the remote is asked, chained moves ---


@pytest.mark.parametrize(
    ("args", "probe"),
    [
        (["--no-dry-run", "origin", "pr"], None),
        (["--receive-pack=/bin/true", "origin", "pr"], None),
        (["--exec", "/bin/true", "origin", "pr"], None),
        (["-fu", "origin", "pr"], None),  # a bundle of short options is never unpacked: unknown
        (
            ["-u", "--force", "-q", "origin", "pr"],
            ["--force", "--dry-run", "--porcelain", "--no-verify", "--", "origin", "pr"],
        ),
        (
            ["--all", "--force-with-lease=pr:abc", "origin"],
            [
                "--all",
                "--force-with-lease=pr:abc",
                "--dry-run",
                "--porcelain",
                "--no-verify",
                "--",
                "origin",
            ],
        ),
        (
            ["--repo", "origin", "--all", "-o", "ci.skip", "--push-option=x"],
            ["--all", "--dry-run", "--porcelain", "--no-verify", "--", "origin"],
        ),
        (
            ["--repo=upstream", ":"],
            ["--dry-run", "--porcelain", "--no-verify", "--", "upstream", ":"],
        ),
        (
            ["origin", "--", "-odd"],
            ["--dry-run", "--porcelain", "--no-verify", "--", "origin", "-odd"],
        ),
    ],
)
def test_a_probe_passes_on_only_the_options_it_knows(args, probe):
    """F1: the dry run replays only the ref-choosing options it knows, its own options before the ``--`` that ends
    them; any other option means no probe, since ``--no-dry-run`` after ``--dry-run`` would push for real."""
    assert _common().probe_args(args) == probe


@pytest.mark.slow  # spawns git and the guards; pre-commit installs and a real push
@pytest.mark.parametrize(
    "command", ["git push --no-dry-run origin pr", "git push --no-dry-run --all origin"]
)
def test_a_no_dry_run_push_never_pushes_from_the_guard(pushed, forge, merged, tmp_path, command):
    """F1: pr (an open, held PR) holds a clean base merge the remote lacks; neither guard's probe sends it, both refuse,
    and so does git's own pre-push hook."""
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude(command, merged, env)
        assert code == 2, (guard, err)
        assert (
            git(merged, "ls-remote", str(tmp_path / "origin.git"), "refs/heads/pr").split()[0]
            == pushed.tip
        ), guard
    forge.set(pulls=[pull(sha=pushed.tip, labels=["loop:hold"])], **HELD)
    code, out, remote = pushed(["push_merge_guard", "hold_guard"], "--no-dry-run", "pr")
    assert code == 1, out
    assert remote["pr"] == pushed.tip


DEST = "git@github.com:acme/dest.git"


@pytest.mark.slow  # spawns git and the guards
def test_the_claude_hooks_ask_about_the_repo_a_push_lands_in(merged, forge):
    """F2: origin fetches acme/source but pushes to acme/dest (``pushurl``): the open, held PR asked about is dest's."""
    git(merged, "remote", "set-url", "origin", "git@github.com:acme/source.git")
    git(merged, "config", "remote.origin.pushurl", DEST)
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        forge.set(pulls=OPEN_INTO_MAIN, repo="acme/dest", **HELD)
        code, err = claude("git push origin pr", merged, env)
        assert code == 2, (guard, err)
        assert "repos/acme/dest/" in forge.asked() and "repos/acme/source/" not in forge.asked(), (
            guard
        )


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize("script", ["push_merge_guard.py", "hold_guard.py"])
@pytest.mark.parametrize("told", ["pushurl", "hook-url", "pre-commit-url"])
def test_git_s_own_hook_asks_about_the_repo_a_push_lands_in(merged, forge, script, told):
    """F2: git hands its hook the URL it pushes to; with origin fetching acme/source, the PR asked about is acme/dest's,
    whether the clone configures that URL as ``pushurl``, git names it alone (a ``pushInsteadOf``, say), or pre-commit
    exports it."""
    git(merged, "remote", "set-url", "origin", "git@github.com:acme/source.git")
    if told == "pushurl":
        git(merged, "config", "remote.origin.pushurl", DEST)
    argv = ["--git-pre-push"] if told == "pre-commit-url" else ["--git-pre-push", "origin", DEST]
    env = {**os.environ, **forge.env}
    if told == "pre-commit-url":
        env |= {"PRE_COMMIT_REMOTE_NAME": "origin", "PRE_COMMIT_REMOTE_URL": DEST}
    forge.set(pulls=OPEN_INTO_MAIN, repo="acme/dest", **HELD)
    done = subprocess.run(
        [sys.executable, str(GATEKEEPER / script), *argv],
        input=row(merged),
        capture_output=True,
        text=True,
        cwd=merged,
        env=env,
        check=False,
    )
    assert done.returncode == 1 and done.stderr, done.stderr
    assert "repos/acme/dest/" in forge.asked() and "repos/acme/source/" not in forge.asked()


def _git_spy(tmp_path: Path, env: dict[str, str]) -> tuple[dict[str, str], Path]:
    """``env`` with a git wrapper that logs every invocation (no artificial sleep), and the log path."""
    real = shutil.which("git")
    spy = tmp_path / "spy-git"
    spy.mkdir(parents=True)
    log = tmp_path / "spy-git.log"
    log.write_text("")
    (spy / "git").write_text(f'#!/bin/sh\necho "$*" >> {log}\nexec {real} "$@"\n')
    (spy / "git").chmod(0o755)
    return {**env, "PATH": f"{spy}:{env['PATH']}"}, log


@pytest.mark.slow  # spawns git and the guards
def test_an_opted_out_push_asks_no_remote(merged, forge, tmp_path):
    """F3: with ``push_merge: off``, the merge guard returns before it reads the base, the push's rows or the forge."""
    switch_file(merged.main, PUSH_OFF)
    env, log = _git_spy(tmp_path, dict(forge.env))
    forge.set(pulls=OPEN_INTO_MAIN)
    assert claude("git push --all origin", merged, env) == (0, "")
    assert claude("git push origin pr", merged, dict(env)) == (0, "")
    assert run_hook(MERGE, merged, row(merged), env=env) == (0, "")
    assert not [
        line
        for line in log.read_text().splitlines()
        if "push" in line.split() or "ls-remote" in line
    ]
    assert forge.asked() == ""


@pytest.mark.slow  # spawns git and the guards
def test_a_push_naming_its_branch_never_probes_the_remote(merged, forge, tmp_path):
    """F3: ``git push origin pr`` sends what its arguments say; only a push whose refs depend on the remote's (every
    branch, matching, wildcard, or multiple refspecs) runs git's dry run."""
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        env, log = _git_spy(tmp_path / guard, env)
        assert claude("git push origin pr", merged, dict(env))[0] == 2, guard
        assert "--dry-run" not in log.read_text(), guard
        assert claude("git push --all origin", merged, dict(env))[0] == 2, guard
        assert "--dry-run" in log.read_text(), guard


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize("move", ["switch", "checkout"])
def test_a_pending_merge_stays_on_its_branch_after_a_switch(fresh, forge, move):
    """F4: a merge of the base on pr is pr's whatever is checked out after it: pushing pr is refused, pushing other
    (an open PR with no merge) is not."""
    git(fresh, "branch", "other", "pr")
    forge.set(pulls=[pull(branch="pr"), pull(number=8, branch="other")])
    merge = f"git merge --no-edit origin/main && git {move} other"
    code, err = claude(f"{merge} && git push origin pr", fresh, dict(forge.env))
    assert code == 2 and "merges the base into a PR branch" in err, err
    assert claude(f"{merge} && git push origin other", fresh, dict(forge.env)) == (0, "")


@pytest.mark.slow  # spawns git and the guards
@pytest.mark.parametrize(
    ("change", "push", "guards"),
    [
        ("git commit -q --allow-empty -m change", "git push origin pr", ["hold"]),
        ("git commit -q --allow-empty -m change", "git push --all origin", ["hold"]),
        ("sh -c 'git commit -q --allow-empty -m change'", "git push --all origin", ["hold"]),
        ("git commit -q --amend --no-edit", "git push --all origin", ["push", "hold"]),
        ("sh -c 'git commit -q --amend --no-edit'", "git push --all origin", ["push"]),
    ],
    ids=["named", "all", "all-nested", "amended-merge", "amended-merge-nested"],
)
def test_a_tip_the_command_moves_is_judged_without_a_probe(
    pushed, forge, merged, change, push, guards
):
    """F5: pr (an open, held PR) holds a clean base merge and is up to date on the remote, so a probe now would skip
    it; a commit earlier in the command moves its tip, so the push is judged from its arguments."""
    git(merged, "push", "-q", "--no-verify", "origin", "HEAD:pr")
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        if guard not in guards:
            continue
        code, err = claude(f"{change} && {push}", merged, env)
        assert code == 2, (guard, err)
        assert guard == "push" or "#7 is held" in err, err


@pytest.mark.slow  # spawns git and the guards
@pytest.mark.parametrize("told", ["hook-url", "pushurl"])
@pytest.mark.parametrize("guard", ["push", "hold"])
def test_the_base_is_read_at_the_url_a_push_goes_to(
    fresh, forge, tmp_path, bare_template, guard, told
):
    """F2: origin's fetch URL can't be reached and recorded main as its default; the URL pushed to (git's hook <url>
    or ``pushurl``) answers trunk. Judged against trunk, pr's merge of main is no base merge (push), and the commit
    closing held #9, already on trunk, is not pushed (hold); judged against main, each is refused."""
    bare = tmp_path / "dest.git"
    shutil.copytree(bare_template, bare)
    dest_url = "git@github.com:acme/dest.git"
    git(fresh, "config", f"url.{bare}.insteadOf", dest_url)
    if guard == "push":
        git(fresh, "merge", "-q", "--no-edit", "main")
        trunk = git(fresh, "rev-parse", "main^")
        forge.set(
            pulls=[
                pull(base="trunk", repo="acme/dest"),
                pull(number=8, base="main", repo="acme/widgets"),
                pull(number=9, base="main", repo="acme/dest"),
            ]
        )
    else:
        git(fresh, "commit", "-q", "--allow-empty", "-m", "fix\n\nCloses #9")
        trunk = git(fresh, "rev-parse", "HEAD")
        git(fresh, "commit", "-q", "--allow-empty", "-m", "more")
        forge.set(pulls=[], labels={"9": ["loop:hold"]})
    git(fresh, "push", "-q", "--no-verify", str(bare), "main", f"{trunk}:refs/heads/trunk")
    subprocess.run(["git", "-C", str(bare), "symbolic-ref", "HEAD", "refs/heads/trunk"], check=True)
    git(fresh, "update-ref", "refs/remotes/origin/trunk", trunk)
    script = GATEKEEPER / f"{'push_merge' if guard == 'push' else 'hold'}_guard.py"
    env = {**forge.env, "_guard": guard}
    if told == "hook-url":
        assert run_hook(script, fresh, row(fresh), env=forge.env, url=dest_url) == (0, "")
        if guard == "hold":
            assert "repos/acme/dest/pulls" in forge.asked()
        assert (
            run_hook(script, fresh, row(fresh), env=forge.env)[0] == 1
        )  # the fetch URL's recorded main
    else:
        assert (
            claude("git push origin pr", fresh, dict(env))[0] == 2
        )  # no pushurl: the recorded main
        git(fresh, "config", "remote.origin.pushurl", dest_url)
        assert claude("git push origin pr", fresh, dict(env)) == (0, "")
        if guard == "hold":
            assert "repos/acme/dest/pulls" in forge.asked()


@pytest.mark.slow  # pre-commit installs and real pushes
def test_pre_commit_probes_only_a_push_the_remote_decides(fresh, forge, tmp_path, bare_template):
    """F3/F4: under pre-commit a single explicit branch push ``git push origin pr`` skips ``--dry-run``; multi-ref
    and ``--all`` pushes probe git so already-synced branches are not falsely refused."""
    log = (
        tmp_path / "git-trace.log"
    )  # git runs a hook with its own exec-path first on PATH: a git spy never sees it
    forge.env = {**forge.env, "GIT_TRACE": str(log)}
    forge.set(pulls=[])
    push = install_pre_push(
        fresh, tmp_path, forge, ["push_merge_guard", "hold_guard"], bare_template
    )
    log.write_text("")
    assert push("pr")[0] == 0
    assert "--dry-run" not in log.read_text()
    tree = git(fresh, "rev-parse", "main^{tree}")
    git(fresh, "branch", "aaa", git(fresh, "commit-tree", "-m", "spike", tree, "-p", "main"))
    log.write_text("")
    assert push("aaa", "pr")[0] == 0
    assert "--dry-run" in log.read_text()
    git(fresh, "branch", "aab", git(fresh, "commit-tree", "-m", "spike2", tree, "-p", "main"))
    log.write_text("")
    assert (
        push("--all")[0] == 0
    )  # aab holds a commit the remote lacks, so pre-commit runs the guards
    assert "--dry-run" in log.read_text()


@pytest.mark.slow  # pre-commit installs and real pushes
@pytest.mark.parametrize("guard", ["push_merge_guard", "hold_guard"])
@pytest.mark.parametrize("annotated", [False, True])
def test_wildcard_tag_source_push_into_pr_branch_is_refused(
    merged, forge, tmp_path, bare_template, guard, annotated
):
    """Pass 6 F2: ``git push origin aaa 'refs/tags/v*:refs/heads/pr*'`` updates held/clean-merge ``pr1`` from a tag
    source (lightweight or annotated); both guards refuse under real pre-commit, Claude hooks, and offline fallback."""
    head = git(merged, "rev-parse", "pr")
    parent = git(merged, "rev-parse", "pr^")
    tree = git(merged, "rev-parse", "main^{tree}")
    git(merged, "branch", "aaa", git(merged, "commit-tree", "-m", "spike", tree, "-p", "main"))
    if annotated:
        git(merged, "tag", "-a", "v1", "-m", "rel", head)
    else:
        git(merged, "tag", "v1", head)
    forge.set(pulls=[pull(number=7, branch="pr1", base="main")], labels={"7": ["loop:hold"]})
    push = install_pre_push(merged, tmp_path / guard, forge, [guard], bare_template)
    pushurl = git(merged, "remote", "get-url", "--push", "origin")
    git(merged, "push", "-q", "--no-verify", "origin", f"{parent}:refs/heads/pr1")
    code, _out, err = push("aaa", "refs/tags/v*:refs/heads/pr*")
    assert code != 0, (guard, err)
    assert git(merged, "ls-remote", pushurl, "refs/heads/pr1").split()[0] == parent
    claude_guard = "push" if guard == "push_merge_guard" else "hold"
    env = {**forge.env, "_guard": claude_guard}
    code, err = claude("git push origin aaa 'refs/tags/v*:refs/heads/pr*'", merged, env)
    assert code == 2, (guard, err)
    # Offline fallback (resolve_push_targets directly) must also expand tag wildcards into refs/heads/
    rows = _common().resolve_push_targets(["origin", "aaa", "refs/tags/v*:refs/heads/pr*"], merged)
    assert rows is not None
    assert any(dst == "refs/heads/pr1" and oid == head for _src, oid, dst in rows), rows


@pytest.mark.slow  # spawns git and the guards
@pytest.mark.parametrize("move", ["switch", "checkout"])
def test_switch_or_checkout_remote_only_slashed_branch_is_guarded(merged, forge, move):
    """Pass 6 F3: ``git switch feature/pr && git push origin HEAD`` (and ``checkout``) DWIM-creates local
    ``feature/pr`` from ``refs/remotes/origin/feature/pr``; both guards keep the branch name and tip."""
    head = git(merged, "rev-parse", "pr")
    git(merged, "update-ref", "refs/remotes/origin/feature/pr", head)
    git(merged, "checkout", "-q", "--detach", "main")
    for guard, env in _both(forge, [pull(number=7, branch="feature/pr", base="main")]):
        code, err = claude(f"git {move} feature/pr && git push origin HEAD", merged, dict(env))
        assert code == 2, (guard, move, err)
        assert guard == "push" or "#7 is held" in err, err
    # Control: an explicit remote-tracking ref `origin/feature/pr` detaches HEAD (no local branch named origin/feature/pr)
    common = _common()
    assert common.simulated_checkout(merged, ("feature/pr", None)) == (
        "feature/pr",
        "refs/remotes/origin/feature/pr",
    )
    assert common.simulated_checkout(merged, ("origin/feature/pr", None)) == (
        None,
        "origin/feature/pr",
    )


@pytest.mark.slow  # pre-commit installs and real pushes
@pytest.mark.parametrize("guard", ["push_merge_guard", "hold_guard"])
def test_multi_ref_push_with_unchanged_pr_allows_spike(
    merged, forge, tmp_path, bare_template, guard
):
    """Pass 6 F4: ``git push origin aaa pr`` when ``pr`` already matches the remote only updates spike ``aaa``;
    both guards allow it under real pre-commit and Claude hooks, while still refusing when ``pr`` also advances."""
    tree = git(merged, "rev-parse", "main^{tree}")
    spike = git(merged, "commit-tree", "-m", "spike", tree, "-p", "main")
    git(merged, "branch", "aaa", spike)
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    push = install_pre_push(merged, tmp_path / guard, forge, [guard], bare_template)
    pushurl = git(merged, "remote", "get-url", "--push", "origin")
    git(merged, "push", "-q", "--no-verify", "origin", "pr")  # pr synced on remote
    code, _out, err = push("aaa", "pr")
    assert code == 0, (guard, err)
    assert git(merged, "ls-remote", pushurl, "refs/heads/aaa").split()[0] == spike
    # Claude hook on synced pr + moving aaa also allows
    claude_guard = "push" if guard == "push_merge_guard" else "hold"
    git(merged, "branch", "-f", "aaa", git(merged, "commit-tree", "-m", "s2", tree, "-p", spike))
    assert claude("git push origin aaa pr", merged, {**forge.env, "_guard": claude_guard}) == (
        0,
        "",
    )
    # Sibling: when pr is behind on remote (so both aaa and pr advance), the guard refuses
    parent = git(merged, "rev-parse", "pr^")
    git(merged, "push", "-q", "--no-verify", "origin", f"{parent}:refs/heads/pr", "--force")
    code, _out, err = push("aaa", "pr")
    assert code != 0, (guard, err)


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize(
    "prefix",
    ["git fetch origin", "git merge origin/main", "git pull origin main"],
)
def test_opted_out_chained_fetch_merge_pull_push_makes_no_network_calls(
    merged, forge, tmp_path, prefix
):
    """Pass 6 F5: with ``push_merge: off`` in ``guards.local.yml``, chained fetch/merge/pull + push checks
    opt-out before calling ``base_ref`` (zero ``ls-remote`` or ``push`` calls in normal clones and linked worktrees)."""
    switch_file(merged.main, PUSH_OFF)
    env, log = _git_spy(tmp_path, dict(forge.env))
    forge.set(pulls=OPEN_INTO_MAIN)
    assert claude(f"{prefix} && git push origin pr", merged, env) == (0, "")
    ran = log.read_text().splitlines()
    assert not [line for line in ran if "ls-remote" in line or "push" in line.split()], ran
    assert forge.asked() == ""


@pytest.mark.slow  # pre-commit installs and real pushes
@pytest.mark.parametrize("guard", ["push_merge_guard", "hold_guard"])
@pytest.mark.parametrize(
    "git_opts",
    [
        ["-c", "push.default=matching"],
        ["-c", "remote.origin.push=aaa", "-c", "remote.origin.push=pr"],
    ],
)
def test_pre_commit_preserves_command_level_push_config(
    merged, forge, tmp_path, bare_template, guard, git_opts
):
    """Pass 7 F1: ``git -c push.default=matching push origin`` and ``git -c remote.origin.push=aaa -c
    remote.origin.push=pr push origin`` preserve safe push-selection ``-c`` options during pre-commit row recovery
    so a held or clean-merge ``pr`` behind spike ``aaa`` is still refused (and unsafe ``-c`` keys are ignored)."""
    parent = git(merged, "rev-parse", "pr^")
    tree = git(merged, "rev-parse", "main^{tree}")
    aaa_old = git(merged, "commit-tree", "-m", "spike-old", tree, "-p", "main")
    aaa_new = git(merged, "commit-tree", "-m", "spike-new", tree, "-p", aaa_old)
    git(merged, "branch", "aaa", aaa_new)
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    install_pre_push(merged, tmp_path / guard, forge, [guard], bare_template)
    pushurl = git(merged, "remote", "get-url", "--push", "origin")
    git(
        merged,
        "push",
        "-q",
        "--no-verify",
        "origin",
        f"{aaa_old}:refs/heads/aaa",
        f"{parent}:refs/heads/pr",
    )
    env = {
        **os.environ,
        **forge.env,
        "PRE_COMMIT_HOME": str(tmp_path / guard / "pc-home"),
    }
    done = subprocess.run(
        ["git", "-C", str(merged), *git_opts, "push", "origin"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert done.returncode != 0, (guard, git_opts, done.stdout, done.stderr)
    assert git(merged, "ls-remote", pushurl, "refs/heads/pr").split()[0] == parent
    # Unsafe command-executing `-c` options must never pass git_config_opts()
    assert _common().git_config_opts(
        [
            "git",
            "-c",
            "core.sshCommand=touch /tmp/pwn",
            "-c",
            "push.default=matching",
            "push",
            "origin",
        ]
    ) == ["-c", "push.default=matching"]


@pytest.mark.slow  # spawns git and the guards
@pytest.mark.parametrize(
    "create_cmd",
    [
        "git switch -c new pr",
        "git checkout -b new pr",
        "git switch -C existing pr",
        "git checkout -B existing pr",
    ],
)
@pytest.mark.parametrize("source_ref", ["short", "full"])
def test_created_or_reset_branch_pushed_by_name_uses_simulated_tip(
    merged, forge, create_cmd, source_ref
):
    """Pass 7 F2: creating or resetting a branch (``switch -c/-C``, ``checkout -b/-B``) and pushing it by its own
    name (``new:refs/heads/pr`` or ``refs/heads/new:refs/heads/pr``) resolves the simulated start point in both
    push_merge_guard and hold_guard (checkouts and linked worktrees)."""
    git(merged, "branch", "existing", "main")
    git(merged, "checkout", "-q", "--detach", "main")
    branch = create_cmd.split()[3]
    src = branch if source_ref == "short" else f"refs/heads/{branch}"
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude(
            f"{create_cmd} && git push origin {src}:refs/heads/pr", merged, dict(env)
        )
        assert code == 2, (guard, create_cmd, source_ref, err)
        assert guard == "push" or "#7 is held" in err, err


@pytest.mark.slow  # pre-commit installs and real pushes
@pytest.mark.parametrize("guard", ["push_merge_guard", "hold_guard"])
@pytest.mark.parametrize("via", ["cli_override_stored_simple", "env_git_config_count"])
def test_pre_commit_command_and_env_push_default_overrides_stored_config(
    merged, forge, tmp_path, bare_template, guard, via
):
    """Pass 8 F3 & F4: ``-c push.default=matching`` overrides a stored ``push.default=simple`` (effective last value
    wins, not first from ``--get-all``), and inherited ``GIT_CONFIG_COUNT``/``GIT_CONFIG_KEY_0``/``GIT_CONFIG_VALUE_0``
    survives ``.pre-commit-config.yaml``'s shell wrapper until Python's ``clear_git_env()`` snapshots it."""
    parent = git(merged, "rev-parse", "pr^")
    tree = git(merged, "rev-parse", "main^{tree}")
    aaa_old = git(merged, "commit-tree", "-m", "spike-old", tree, "-p", "main")
    aaa_new = git(merged, "commit-tree", "-m", "spike-new", tree, "-p", aaa_old)
    git(merged, "branch", "aaa", aaa_new)
    if via == "cli_override_stored_simple":
        git(merged, "config", "push.default", "simple")
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    install_pre_push(merged, tmp_path / guard, forge, [guard], bare_template)
    pushurl = git(merged, "remote", "get-url", "--push", "origin")
    git(
        merged,
        "push",
        "-q",
        "--no-verify",
        "origin",
        f"{aaa_old}:refs/heads/aaa",
        f"{parent}:refs/heads/pr",
    )
    env = {
        **os.environ,
        **forge.env,
        "PRE_COMMIT_HOME": str(tmp_path / guard / "pc-home"),
    }
    if via == "env_git_config_count":
        env.update(
            {
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "push.default",
                "GIT_CONFIG_VALUE_0": "matching",
            }
        )
        cmd = ["git", "-C", str(merged), "push", "origin"]
    else:
        cmd = ["git", "-C", str(merged), "-c", "push.default=matching", "push", "origin"]
    done = subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)
    assert done.returncode != 0, (guard, via, done.stdout, done.stderr)
    assert git(merged, "ls-remote", pushurl, "refs/heads/pr").split()[0] == parent


@pytest.mark.slow  # spawns git and the guards
@pytest.mark.parametrize(
    "command",
    [
        "git -c remote.origin.pushurl=git@github.com:acme/dest.git push origin pr",
        "git merge origin/main && git -c remote.origin.pushurl=git@github.com:acme/dest.git push origin pr",
    ],
)
def test_claude_command_level_pushurl_queries_destination_repo(merged, forge, command):
    """Pass 8 F5: ``git -c remote.origin.pushurl=git@github.com:acme/dest.git push origin pr`` (and chained merges)
    resolves ``acme/dest`` for ``repo_of`` and ``base_ref`` in both ``hold_guard`` and ``push_merge_guard``, refusing
    when the open/held PR lives only in ``acme/dest`` (not fetch repo ``acme/widgets``)."""
    # Only acme/dest has the open held PR #7; fetch repo acme/widgets has no PRs.
    if "merge origin/main" in command:
        git(merged, "reset", "--hard", "-q", "pr^")
    for guard, env in _both(forge, []):
        forge.set(
            repo="acme/dest",
            pulls=OPEN_INTO_MAIN,
            labels={"7": ["loop:hold"]},
        )
        code, err = claude(command, merged, dict(env))
        assert code == 2, (guard, command, err, forge.asked())
        assert "repos/acme/dest/pulls" in forge.asked(), (guard, forge.asked())
        assert "repos/acme/widgets/pulls" not in forge.asked(), (guard, forge.asked())


@pytest.mark.slow  # pre-commit installs and real pushes
@pytest.mark.parametrize("guard", ["push_merge_guard", "hold_guard"])
@pytest.mark.parametrize("via", ["stored", "cli_flag"])
def test_remote_mirror_config_guards_all_pushed_branches(
    merged, forge, tmp_path, bare_template, guard, via
):
    """Pass 9 F2: ``remote.origin.mirror=true`` (stored or via ``-c remote.origin.mirror=true``) sends every local
    branch on ``git push origin`` just like ``--mirror``; both ``push_merge_guard`` and ``hold_guard`` refuse when
    ``pr`` advances alongside spike ``aaa``, in both real pre-commit and Claude hooks across checkouts and worktrees."""
    parent = git(merged, "rev-parse", "pr^")
    tree = git(merged, "rev-parse", "main^{tree}")
    aaa_old = git(merged, "commit-tree", "-m", "spike-old", tree, "-p", "main")
    aaa_new = git(merged, "commit-tree", "-m", "spike-new", tree, "-p", aaa_old)
    git(merged, "branch", "aaa", aaa_new)
    git(merged, "checkout", "-q", "aaa")
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    install_pre_push(merged, tmp_path / guard, forge, [guard], bare_template)
    pushurl = git(merged, "remote", "get-url", "--push", "origin")
    git(
        merged,
        "push",
        "-q",
        "--no-verify",
        "origin",
        f"{aaa_old}:refs/heads/aaa",
        f"{parent}:refs/heads/pr",
    )
    if via == "stored":
        git(merged, "config", "remote.origin.mirror", "true")
    # Real pre-commit hook must refuse and leave pr unchanged on remote
    env = {
        **os.environ,
        **forge.env,
        "PRE_COMMIT_HOME": str(tmp_path / guard / "pc-home"),
    }
    git_opts = ["-c", "remote.origin.mirror=true"] if via == "cli_flag" else []
    done = subprocess.run(
        ["git", "-C", str(merged), *git_opts, "push", "origin"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert done.returncode != 0, (guard, via, done.stdout, done.stderr)
    assert git(merged, "ls-remote", pushurl, "refs/heads/pr").split()[0] == parent
    # Shipped Claude hook must refuse the same command too
    claude_guard = "push" if guard == "push_merge_guard" else "hold"
    cmd = "git -c remote.origin.mirror=true push origin" if via == "cli_flag" else "git push origin"
    code, err = claude(cmd, merged, {**forge.env, "_guard": claude_guard})
    assert code == 2, (guard, via, cmd, err)
    assert claude_guard == "push" or "#7 is held" in err, err


@pytest.mark.slow  # spawns git and the guards
@pytest.mark.parametrize(
    ("mapping", "local_branch", "ref_arg"),
    [
        ("refs/heads/aaa:refs/heads/pr", "aaa", "aaa"),
        ("refs/heads/aaa:refs/heads/pr", "aaa", "refs/heads/aaa"),
        ("refs/heads/feature/*:refs/heads/*", "feature/pr", "feature/pr"),
    ],
)
def test_claude_named_branch_push_applies_remote_push_refspec_mapping(
    merged, forge, mapping, local_branch, ref_arg
):
    """Pass 9 F3: when ``remote.origin.push`` remaps a local branch (e.g. ``refs/heads/aaa:refs/heads/pr`` or
    ``refs/heads/feature/*:refs/heads/*``), an explicit single-source push without ``:<dst>`` (``git push origin aaa``,
    ``refs/heads/aaa``, or ``feature/pr``) resolves to ``refs/heads/pr`` in both ``push_merge_guard`` and
    ``hold_guard`` across checkouts and linked worktrees."""
    pr_tip = git(merged, "rev-parse", "pr")
    git(merged, "branch", local_branch, pr_tip)
    git(merged, "checkout", "-q", local_branch)
    git(merged, "config", "remote.origin.push", mapping)
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude(f"git push origin {ref_arg}", merged, dict(env))
        assert code == 2, (guard, mapping, ref_arg, err, forge.asked())
        assert "head=acme:pr" in forge.asked(), (guard, mapping, ref_arg, forge.asked())
        assert guard == "push" or "#7 is held" in err, err


@pytest.mark.slow  # spawns git and the guards
def test_claude_bare_head_push_ignores_branch_remote_push_mapping(
    merged, forge, tmp_path, bare_template
):
    """Pass 10 F3: unlike named-branch pushes, ``git push origin HEAD`` pushes to ``refs/heads/<current>`` rather
    than applying ``remote.origin.push=refs/heads/aaa:refs/heads/pr`` (matching ``git push --dry-run --porcelain
    origin HEAD``): when ``aaa`` is checked out, both guards judge ``aaa`` (refusing when ``aaa`` has an open/held
    PR, allowing when only ``pr`` has an open/held PR)."""
    bare = tmp_path / "origin.git"
    shutil.copytree(bare_template, bare)
    pr_tip = git(merged, "rev-parse", "pr")
    git(merged, "branch", "aaa", pr_tip)
    git(merged, "checkout", "-q", "aaa")
    git(merged, "config", f"url.{bare}.insteadOf", "git@github.com:acme/widgets.git")
    git(merged, "config", "remote.origin.push", "refs/heads/aaa:refs/heads/pr")
    git(merged, "push", "-q", "--no-verify", "origin", "main")
    # Confirm Git itself pushes HEAD -> refs/heads/aaa, not refs/heads/pr
    dry = git(merged, "push", "--dry-run", "--porcelain", "origin", "HEAD")
    assert "HEAD:refs/heads/aaa" in dry and "refs/heads/pr" not in dry, dry
    # When only `pr` has an open/held PR, pushing HEAD (which targets `aaa`) must be allowed by both guards
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude("git push origin HEAD", merged, dict(env))
        assert code == 0, (guard, err, forge.asked())
        assert "head=acme:pr" not in forge.asked(), (guard, forge.asked())
    # When `aaa` has an open/held PR, pushing HEAD must be refused by both guards
    for guard, env in _both(forge, [pull(number=7, branch="aaa", base="main")]):
        code, err = claude("git push origin HEAD", merged, dict(env))
        assert code == 2, (guard, err, forge.asked())
        assert "head=acme:aaa" in forge.asked(), (guard, forge.asked())
        assert guard == "push" or "#7 is held" in err, err


@pytest.mark.slow  # spawns git and the guards
def test_pushinsteadof_targets_destination_repo_for_both_guards(merged, forge):
    """Pass 10 F2: ``url.git@github.com:acme/dest.git.pushInsteadOf = git@github.com:acme/widgets.git`` redirects
    pushes from fetch repo ``acme/widgets`` to ``acme/dest``; both ``push_merge_guard`` and ``hold_guard`` query
    ``acme/dest`` (not ``acme/widgets``) and refuse when the open/held PR lives only in ``acme/dest``."""
    git(
        merged,
        "config",
        "url.git@github.com:acme/dest.git.pushInsteadOf",
        "git@github.com:acme/widgets.git",
    )
    for guard, env in _both(forge, []):
        forge.set(repo="acme/dest", pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
        code, err = claude("git push origin pr", merged, dict(env))
        assert code == 2, (guard, err, forge.asked())
        assert "repos/acme/dest/pulls" in forge.asked(), (guard, forge.asked())
        assert "repos/acme/widgets/pulls" not in forge.asked(), (guard, forge.asked())


@pytest.mark.slow  # spawns git and the guards
def test_non_github_pushurl_does_not_conflate_with_fetch_repo(
    merged, forge, tmp_path, bare_template
):
    """Pass 10 F2: an explicit non-GitHub ``remote.origin.pushurl`` (e.g. a local/non-GitHub mirror) never falls
    back to fetch repo ``acme/widgets``; ``hold_guard`` makes zero API queries to ``acme/widgets`` and allows the
    push in both raw pre-push hook and Claude hook modes."""
    bare = tmp_path / "mirror.git"
    shutil.copytree(bare_template, bare)
    git(merged, "config", "remote.origin.pushurl", str(bare))
    forge.set(repo="acme/widgets", pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    # Raw --git-pre-push hook (receives git's rewritten push <url>)
    assert run_hook(HOLD, merged, row(merged), env=forge.env, url=str(bare)) == (0, "")
    assert forge.asked() == ""
    # Claude PreToolUse hook
    assert claude("git push origin pr", merged, {**forge.env, "_guard": "hold"}) == (0, "")
    assert forge.asked() == ""


@pytest.mark.slow  # spawns git and the guards
def test_chained_switch_and_checkout_preserve_simulated_head(merged, fresh, forge):
    """Pass 10 F4: chained ``git switch <ref> && git switch -c <new> && git push origin HEAD:refs/heads/pr`` and
    ``git checkout <ref> && git checkout -b <next> && git push origin HEAD:refs/heads/pr`` preserve the first move's
    simulated ``HEAD`` commit instead of falling back to on-disk ``HEAD``."""
    # 1. push_merge_guard: start on detached clean `main`; `feature` holds the clean base merge
    pr_tip = git(merged, "rev-parse", "pr")
    git(merged, "branch", "feature", pr_tip)
    git(merged, "checkout", "-q", "--detach", "main")
    forge.set(pulls=OPEN_INTO_MAIN)
    code, err = claude(
        "git switch feature && git switch -c new && git push origin HEAD:refs/heads/pr",
        merged,
        {**forge.env, "_guard": "push"},
    )
    assert code == 2, err
    assert "push_merge_guard: refused" in err, err
    # 2. hold_guard: start on clean `main`; `held-src` closes held issue #9
    git(fresh, "commit", "-q", "--allow-empty", "-m", "work\n\nCloses #9")
    git(fresh, "branch", "held-src", "HEAD")
    git(fresh, "checkout", "-q", "main")
    forge.set(pulls=[], labels={"9": ["loop:hold"]})
    code, err = claude(
        "git checkout held-src && git checkout -b next && git push origin HEAD:refs/heads/pr",
        fresh,
        {**forge.env, "_guard": "hold"},
    )
    assert code == 2, err
    assert "#9 is held" in err, err


@pytest.mark.slow  # spawns python3 -S for both guards and entry points
@pytest.mark.parametrize("script_name", ["push_merge_guard.py", "hold_guard.py"])
def test_both_guards_and_entry_points_pure_stdlib_local_budget(
    merged, tmp_path, monkeypatch, script_name
):
    """Pass 9/10 F1: verify both ``push_merge_guard`` and ``hold_guard`` across both entry points
    (``--git-pre-push`` and Claude ``PreToolUse``), asserting deterministic local work counts (zero subprocesses on
    Claude non-push and non-gated/opted-out pre-push; at most one local ``git`` call and zero network/``gh`` calls on
    a non-merge push) plus cold ``python3 -S`` stdlib execution (zero ``uv`` / PyYAML dependency)."""
    import importlib.util

    script = GATEKEEPER / script_name
    spec = importlib.util.spec_from_file_location(f"_bench_{script.stem}", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    nongated = tmp_path / "nongated"
    nongated.mkdir()
    git(nongated, "init", "-q", "-b", "main")
    (nongated / "a.txt").write_text("a\n")
    git(nongated, "add", "a.txt")
    git(nongated, "commit", "-q", "-m", "init")
    main_oid = git(merged, "rev-parse", "main")
    non_push_payload = {
        "tool_name": "Bash",
        "cwd": str(merged),
        "tool_input": {"command": "echo hi"},
    }
    nongated_row = (
        f"refs/heads/main {git(nongated, 'rev-parse', 'HEAD')} refs/heads/main {'0' * 40}\n"
    )

    # 1. Deterministic local work counts (no wall-clock flakes; zero network/gh calls on local fast paths)
    calls: list[list[str]] = []
    real_run = subprocess.run

    def spy_run(argv, *args, **kwargs):
        calls.append([str(a) for a in argv])
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", spy_run)
    assert mod.verdict(non_push_payload) == (0, "")
    assert calls == [], f"{script_name} non-push Claude spawned subprocesses: {calls}"

    calls.clear()
    if script_name == "push_merge_guard.py":
        # Non-merge fast path on a gated repo: at most 1 local git rev-list call, 0 gh / network calls
        assert (
            mod.git_pre_push(f"refs/heads/main {main_oid} refs/heads/main {main_oid}\n", merged)
            == ""
        )
        assert len(calls) <= 1, calls
        assert all(c[0] == "git" and "ls-remote" not in c and "push" not in c for c in calls), calls
        # Non-gated / opted-out pre-push fast path: 0 subprocesses at all
        calls.clear()
        assert mod.git_pre_push(nongated_row, nongated) == ""
        assert calls == [], f"{script_name} non-gated pre-push spawned subprocesses: {calls}"
    else:
        assert mod.git_pre_push(nongated_row, nongated) == ""
        assert calls == [], f"{script_name} non-gated pre-push spawned subprocesses: {calls}"
    monkeypatch.undo()

    # 2. Pure-stdlib cold subprocess (`python3 -S`, no uv / site-packages / PyYAML) on both entry points
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for mode, args, cwd, stdin_text in (
        ("claude", [], merged, json.dumps(non_push_payload)),
        (
            "git-pre-push",
            ["--git-pre-push"],
            merged if script_name == "push_merge_guard.py" else nongated,
            f"refs/heads/main {main_oid} refs/heads/main {main_oid}\n"
            if script_name == "push_merge_guard.py"
            else nongated_row,
        ),
    ):
        done = subprocess.run(
            [sys.executable, "-S", str(script), *args],
            cwd=cwd,
            input=stdin_text,
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        assert done.returncode == 0, (script_name, mode, done.stderr)


@pytest.mark.slow  # pre-commit installs and real pushes
def test_stacked_unheld_pr_is_not_blocked_by_lower_branch_held_issue(
    fresh, forge, tmp_path, bare_template
):
    """Pass 11 F2: a stacked branch ``upper`` with an open unheld PR into ``lower`` is not blocked by a held issue
    closed only on ``lower``; pushing ``lower`` (no open PR yet, or held PR) is still refused."""
    git(fresh, "checkout", "-q", "-b", "lower", "main")
    git(fresh, "commit", "-q", "--allow-empty", "-m", "lower work\n\nCloses #9")
    git(fresh, "checkout", "-q", "-b", "upper", "lower")
    git(fresh, "commit", "-q", "--allow-empty", "-m", "upper work")
    forge.set(
        pulls=[pull(number=12, branch="upper", base="lower")],
        labels={"9": ["loop:hold"]},
    )
    # Control: pushing `lower` (which has no open PR yet and closes held #9) is still refused in both modes
    code, err = claude("git push origin lower", fresh, {**forge.env, "_guard": "hold"})
    assert code == 2 and "#9 is held" in err, err
    push = install_pre_push(fresh, tmp_path, forge, ["hold_guard"], bare_template)
    code, out, _branches = push("lower")
    assert code != 0 and "#9 is held" in out, out
    # Claude and real pre-commit hold_guard both allow pushing the stacked unheld PR branch `upper`
    assert claude("git push origin upper", fresh, {**forge.env, "_guard": "hold"}) == (0, "")
    code, out, _branches = push("upper")
    assert code == 0 and "hold_guard" in out, out


@pytest.mark.slow  # spawns git and the guards
@pytest.mark.parametrize("push_cmd", ["git push origin @", "git push origin @:pr"])
def test_at_shorthand_targets_checked_out_branch_for_both_guards(merged, forge, push_cmd):
    """Pass 11 F3: Git's ``@`` shorthand for ``HEAD`` targets ``refs/heads/<current>`` (and ``@:pr`` targets
    ``refs/heads/pr``) in both Claude ``push_merge_guard`` and ``hold_guard``."""
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude(push_cmd, merged, dict(env))
        assert code == 2, (guard, push_cmd, err, forge.asked())
        assert "head=acme:pr" in forge.asked(), (guard, push_cmd, forge.asked())
        assert guard == "push" or "#7 is held" in err, err


@pytest.mark.slow  # spawns git and the guards
def test_bare_push_resolves_sole_non_origin_remote(merged, forge, tmp_path, bare_template):
    """Pass 11 F4: when ``origin`` is renamed to a sole remote ``upstream`` and ``push.default=current`` with no
    branch remote configured, bare ``git push`` resolves ``upstream`` and refuses in both Claude guards."""
    bare = tmp_path / "upstream.git"
    shutil.copytree(bare_template, bare)
    git(merged, "remote", "rename", "origin", "upstream")
    git(merged, "config", f"url.{bare}.insteadOf", "git@github.com:acme/widgets.git")
    git(merged, "config", "push.default", "current")
    git(merged, "push", "-q", "--no-verify", "upstream", "main")
    dry = git(merged, "push", "--dry-run", "--porcelain")
    assert "refs/heads/pr:refs/heads/pr" in dry, dry
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude("git push", merged, dict(env))
        assert code == 2, (guard, err, forge.asked())
        assert "repos/acme/widgets/pulls" in forge.asked(), (guard, forge.asked())
        assert guard == "push" or "#7 is held" in err, err


@pytest.mark.slow  # spawns git and the guards
@pytest.mark.parametrize(
    ("command", "refused"),
    [
        ("git merge main && git switch -c copy && git push origin HEAD:pr", True),
        ("git merge main && git checkout -b copy && git push origin HEAD:pr", True),
        ("git merge main && git switch -c copy && git push origin @:pr", True),
        ("git merge main && git switch -c copy && git push origin copy:pr", True),
        ("git merge main && git switch main && git reset --hard HEAD && git push origin pr", True),
        ("git merge main && git reset --hard HEAD && git push origin pr", True),
        ("git merge main && git reset --hard HEAD^1 && git push origin pr", False),
        ("git merge main && git switch -C pr main && git push origin pr", False),
    ],
)
def test_pending_merge_survives_branch_creation_and_unrelated_reset(fresh, forge, command, refused):
    """Pass 11 F5: a pending base merge carries across branch creation (``switch -c`` / ``checkout -b``) and survives
    an unrelated or no-op ``reset`` on another branch (or ``HEAD``), while a real reset of ``pr`` clears it."""
    forge.set(pulls=OPEN_INTO_MAIN)
    code, err = claude(command, fresh, {**forge.env, "_guard": "push"})
    assert (code == 2) is refused, (command, code, err)


@pytest.mark.slow  # spawns git and the guards
@pytest.mark.parametrize(
    "command",
    ["git push origin HEAD:feature#123", "git push origin feature#123"],
)
def test_hash_inside_branch_name_is_not_treated_as_shell_comment(merged, forge, command):
    """Pass 12 F1: ``#`` inside a branch name (``feature#123``) is part of the shell word, not a comment; both
    Claude guards query ``feature#123`` and refuse, while a real ``#`` comment at word start is still ignored."""
    pr_tip = git(merged, "rev-parse", "pr")
    git(merged, "branch", "feature#123", pr_tip)
    git(merged, "checkout", "-q", "feature#123")
    for guard, env in _both(forge, [pull(number=7, branch="feature#123", base="main")]):
        code, err = claude(command, merged, dict(env))
        assert code == 2, (guard, command, err, forge.asked())
        assert "head=acme:feature#123" in forge.asked(), (guard, command, forge.asked())
        assert guard == "push" or "#7 is held" in err, err
    # Control: a real shell comment at word start does not parse commented-out pushes
    assert _common().segments("echo hi # && git push origin pr") == [["echo", "hi"]]
    assert _common().segments("echo hi;#git push origin pr") == [["echo", "hi"]]
    assert _common().segments("git push origin 'feature#123'") == [
        ["git", "push", "origin", "feature#123"]
    ]


@pytest.mark.slow  # spawns git and the guards
def test_abbreviated_heads_destination_resolves_remote_pr_for_both_guards(
    merged, forge, tmp_path, bare_template
):
    """Pass 12 F2: when remote ``origin`` already has ``refs/heads/pr``, ``git push origin HEAD:heads/pr`` updates
    ``refs/heads/pr`` (not ``refs/heads/heads/pr``); both Claude guards refuse both directly (dry-run) and after a
    tip-changing command (``ls-remote`` fallback)."""
    bare = tmp_path / "origin.git"
    shutil.copytree(bare_template, bare)
    parent = git(merged, "rev-parse", "pr^")
    git(merged, "config", f"url.{bare}.insteadOf", "git@github.com:acme/widgets.git")
    git(merged, "push", "-q", "--no-verify", "origin", "main", f"{parent}:refs/heads/pr")
    dry = git(merged, "push", "--dry-run", "--porcelain", "origin", "HEAD:heads/pr")
    assert "HEAD:refs/heads/pr" in dry, dry
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude("git push origin HEAD:heads/pr", merged, dict(env))
        assert code == 2, (guard, err, forge.asked())
        assert "head=acme:pr" in forge.asked(), (guard, forge.asked())
        assert guard == "push" or "#7 is held" in err, err
    # Chained tip-changing command skips dry-run; resolve_push_targets still resolves heads/pr -> refs/heads/pr
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude(
            "git commit --allow-empty -m x && git push origin HEAD:heads/pr", merged, dict(env)
        )
        assert code == 2, (guard, err, forge.asked())
        assert "head=acme:pr" in forge.asked(), (guard, forge.asked())
    # Control: when remote lacks refs/heads/newname, HEAD:heads/newname targets refs/heads/heads/newname (allowed)
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        assert claude("git push origin HEAD:heads/newname", merged, dict(env)) == (0, "")


@pytest.mark.slow  # spawns git and the guards
@pytest.mark.parametrize(
    "command",
    ["git switch spike && git push origin --all", "git checkout spike && git push origin spike pr"],
)
def test_plain_switch_keeps_probe_so_synced_pr_does_not_block_spike(
    merged, forge, tmp_path, bare_template, command
):
    """Pass 12 F3: a plain ``switch``/``checkout`` mutates no branch tips; when ``main`` and a held clean-merge
    ``pr`` are already synchronized on ``origin`` and only ``spike`` is new, HEAD-independent pushes still probe Git
    and allow both Claude guards, while still refusing once ``pr`` actually advances."""
    bare = tmp_path / "origin.git"
    shutil.copytree(bare_template, bare)
    tree = git(merged, "rev-parse", "main^{tree}")
    spike = git(merged, "commit-tree", "-m", "spike", tree, "-p", "main")
    git(merged, "branch", "spike", spike)
    git(merged, "config", f"url.{bare}.insteadOf", "git@github.com:acme/widgets.git")
    git(merged, "push", "-q", "--no-verify", "origin", "main", "pr")
    # Both main and pr are synced on origin; only spike is new -> allowed by both Claude guards
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude(command, merged, dict(env))
        assert code == 0, (guard, command, err)
    # Control: once pr is behind on origin, the same command advances pr and must be refused by both guards
    parent = git(merged, "rev-parse", "pr^")
    git(merged, "push", "-q", "--no-verify", "origin", f"{parent}:refs/heads/pr", "--force")
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude(command, merged, dict(env))
        assert code == 2, (guard, command, err)
        assert guard == "push" or "#7 is held" in err, err


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize(
    "push_cmd",
    ["git push origin --all", "git push origin :", "git push origin pr main"],
)
def test_chained_merge_with_synced_remote_pr_does_not_drop_pr_row(
    fresh, forge, tmp_path, bare_template, push_cmd
):
    """Pass 13 F2: when ``pr`` is already synced on ``origin`` before ``git merge main && git push ...``, the
    pending-merge path must not dry-run the pre-merge tip (which would see ``pr`` as up to date and drop it)."""
    bare = tmp_path / "origin.git"
    shutil.copytree(bare_template, bare)
    git(fresh, "config", f"url.{bare}.insteadOf", "git@github.com:acme/widgets.git")
    git(fresh, "push", "-q", "--no-verify", "origin", "main", "pr")
    git(fresh, "fetch", "-q", "origin")
    forge.set(pulls=OPEN_INTO_MAIN)
    code, err = claude(f"git merge main && {push_cmd}", fresh, {**forge.env, "_guard": "push"})
    assert code == 2, (push_cmd, err)
    assert "push_merge_guard: refused" in err, err


@pytest.mark.slow  # spawns git and the guards
def test_tag_sharing_branch_name_does_not_hide_pr_from_bare_head_push(merged, forge):
    """Pass 13 F3: a tag named ``pr`` makes ``git symbolic-ref --short HEAD`` print ``heads/pr``; reading the full
    symbolic ref keeps ``current_branch()`` returning ``pr`` so bare ``git push origin HEAD`` refuses in both guards."""
    git(merged, "tag", "pr", "main")
    assert _common().current_branch(merged) == "pr"
    for guard, env in _both(forge, OPEN_INTO_MAIN):
        code, err = claude("git push origin HEAD", merged, dict(env))
        assert code == 2, (guard, err, forge.asked())
        assert "head=acme:pr" in forge.asked(), (guard, forge.asked())
        assert guard == "push" or "#7 is held" in err, err


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize("mode", ["env_gh_repo", "inline_gh_repo", "fetch_base_over_fork_pushurl"])
def test_gh_pr_create_checks_selected_base_repo_not_push_fork(fresh, forge, mode):
    """Pass 13 F4: ``gh pr create`` resolves its target repository from ``-R`` / ``GH_REPO`` / fetch base repo rather
    than ``remote.origin.pushurl`` (e.g. a fork), refusing when the base repo holds the issue."""
    git(fresh, "config", "remote.origin.pushurl", "git@github.com:me/widgets.git")
    forge.set(repo="acme/widgets", labels={"9": ["loop:hold"]})
    env = {**forge.env, "_guard": "hold"}
    cmd = 'gh pr create --title test --body "Closes #9"'
    if mode == "env_gh_repo":
        env["GH_REPO"] = "acme/widgets"
    elif mode == "inline_gh_repo":
        cmd = 'GH_REPO=acme/widgets gh pr create --title test --body "Closes #9"'
    code, err = claude(cmd, fresh, env)
    assert code == 2 and "#9 is held" in err, (mode, err, forge.asked())
    assert "repos/acme/widgets/issues/9" in forge.asked(), (mode, forge.asked())
    assert "repos/me/widgets/" not in forge.asked(), (mode, forge.asked())


@pytest.mark.slow  # spawns git and the guard
def test_failed_pulls_lookup_does_not_trigger_pre_pr_commit_fallback_on_stacked_pr(fresh, forge):
    """Pass 13 F5: when the ``pulls`` API call fails (returning None) while issue lookups still work, ``hold_guard``
    does not assume no PR exists and does not scan ``main..upper`` to blame ``upper`` for ``lower``'s held issue."""
    git(fresh, "checkout", "-q", "-b", "lower", "main")
    git(fresh, "commit", "-q", "--allow-empty", "-m", "lower work\n\nCloses #9")
    git(fresh, "checkout", "-q", "-b", "upper", "lower")
    git(fresh, "commit", "-q", "--allow-empty", "-m", "upper work")
    forge.set(fail_pulls=True, labels={"9": ["loop:hold"]})
    assert claude("git push origin upper", fresh, {**forge.env, "_guard": "hold"}) == (0, "")
    upper_row = row(fresh, "refs/heads/upper")
    assert run_hook(HOLD, fresh, upper_row, env=forge.env) == (0, "")
    assert "issues/9" not in forge.asked(), forge.asked()


@pytest.mark.slow  # spawns git and the guard
def test_raw_tag_destination_row_with_held_commit_makes_no_forge_lookup(fresh, forge):
    """Pass 13 F6: a raw pre-push tag row pointing at a commit closing held ``#9`` (with no open PR) is ignored by
    ``hold_guard`` with zero forge lookups and exit 0 (kills mutations removing the ``refs/heads/`` destination filter)."""
    git(fresh, "commit", "-q", "--allow-empty", "-m", "release\n\nCloses #9")
    oid = git(fresh, "rev-parse", "HEAD")
    forge.set(pulls=[], labels={"9": ["loop:hold"]})
    tag_row = f"refs/heads/pr {oid} refs/tags/v1 {'0' * 40}\n"
    assert run_hook(HOLD, fresh, tag_row, env=forge.env) == (0, "")
    assert forge.asked() == "", forge.asked()


@pytest.mark.slow  # spawns git and the guard
@pytest.mark.parametrize(
    "cmd",
    [
        "git -C .. switch pr && git push origin HEAD",
        "git switch pr && git -C .. push origin HEAD",
    ],
)
def test_hold_guard_normalizes_git_dash_c_across_chained_switch_and_push(fresh, forge, cmd):
    """Pass 14 F2: ``git -C ..`` from a subdirectory normalises to the same checkout key as the subdirectory so
    chained ``switch``/``checkout`` and ``push`` share simulated checkout state in ``hold_guard``."""
    sub = fresh / "sub"
    sub.mkdir()
    git(fresh, "checkout", "-q", "main")
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    code, err = claude(cmd, sub, {**forge.env, "_guard": "hold"})
    assert code == 2 and "#7 is held" in err, (cmd, code, err, forge.asked())


@pytest.mark.slow  # spawns git and the guard
def test_push_merge_guard_chained_worktree_add_blocks_merge_and_existing_merged_tip(
    fresh, merged, forge
):
    """Pass 14 F3: ``git worktree add ../wt pr && cd ../wt && ... && git push origin pr`` tracks the worktree's
    branch for pending merges and checks ``gated_repo``/``refused_row`` against the parent repo when ``../wt`` does
    not exist yet."""
    forge.set(pulls=OPEN_INTO_MAIN)
    git(fresh, "checkout", "-q", "main")
    code, err = claude(
        "git worktree add ../wt pr && cd ../wt && git merge origin/main && git push origin pr",
        fresh,
        {**forge.env, "_guard": "push"},
    )
    assert code == 2 and "push_merge_guard: refused" in err, (code, err)

    git(merged, "checkout", "-q", "--detach", "main")
    code2, err2 = claude(
        "git worktree add ../wt-check pr && cd ../wt-check && git push origin pr",
        merged,
        {**forge.env, "_guard": "push"},
    )
    assert code2 == 2 and "push_merge_guard: refused" in err2, (code2, err2)


@pytest.mark.slow  # spawns git and the guard
def test_hold_guard_switch_detach_clears_simulated_branch(fresh, forge):
    """Pass 14 F6: ``git switch --detach pr && git push origin HEAD`` leaves simulated ``HEAD`` detached rather than
    treating it as ``refs/heads/pr``."""
    git(fresh, "checkout", "-q", "main")
    forge.set(pulls=OPEN_INTO_MAIN, labels={"7": ["loop:hold"]})
    code, err = claude(
        "git switch --detach pr && git push origin HEAD",
        fresh,
        {**forge.env, "_guard": "hold"},
    )
    assert code == 0 and err == "", (code, err, forge.asked())
    assert "head=acme:pr" not in forge.asked(), forge.asked()


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
@pytest.mark.parametrize(
    "script", ["push_merge_guard.py", "hold_guard.py", "poll_loop_guard.py", "secret_env_guard.py"]
)
def test_without_the_guards_skill_each_hook_allows_and_says_so(tmp_path, script):
    """A hooks folder with no guards skill anywhere it looks: the guard is off, never a blocked Bash call."""
    lone = tmp_path / "a" / "b" / "c" / "guards-hooks" / "hooks"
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
    assert "found no guards skill" in done.stderr and "guards are off" in done.stderr


@pytest.mark.parametrize(
    "layout",
    [
        ".claude/skills/guards/scripts",
        ".agents/skills/guards/scripts",
        "apm_modules/kzarzycki/agent-skills/guards/skills/guards/scripts",
    ],
)
def test_an_installed_hook_finds_the_guards_skill_apm_deployed(tmp_path, layout):
    """APM puts the hooks in `<project>/.claude/hooks/guards-hooks/hooks/` and the skill they depend on beside
    them; each place it may land is found."""
    project = tmp_path / "project"
    hooks = project / ".claude" / "hooks" / "guards-hooks" / "hooks"
    shutil.copytree(WRAPPERS, hooks, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(GATEKEEPER, project / layout, ignore=shutil.ignore_patterns("__pycache__"))
    sys.path.insert(0, str(hooks))
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "poll_loop_guard_layout", hooks / "poll_loop_guard.py"
        )
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
    finally:
        sys.path.remove(str(hooks))
    assert guard.guards_scripts(hooks) == project / layout


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
@pytest.mark.parametrize("script", ["push_merge_guard.py", "hold_guard.py"])
def test_a_guards_skill_without_the_guard_leaves_its_wrapper_off(tmp_path, script):
    """An older guards skill (its _guard_common.py but not this guard) loads nothing: the wrapper allows and says
    so, never a blocked Bash call."""
    project = tmp_path / "project"
    hooks = project / ".claude" / "hooks" / "guards-hooks" / "hooks"
    shutil.copytree(WRAPPERS, hooks, ignore=shutil.ignore_patterns("__pycache__"))
    skill = project / ".claude" / "skills" / "guards" / "scripts"
    shutil.copytree(GATEKEEPER, skill, ignore=shutil.ignore_patterns("__pycache__"))
    (skill / script).unlink()
    payload = json.dumps(call("git push origin pr", tmp_path))
    done = subprocess.run(
        [sys.executable, str(hooks / script)],
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0
    assert f"has no loadable {script}, so its guard is off" in done.stderr


def test_repo_checkout_guards_scripts_prefers_sibling_over_global_agents(tmp_path):
    """Pass 14 F1: a checkout two levels under ``$HOME`` (e.g. ``~/dev/repo/guards-hooks/hooks``) resolves its
    sibling ``guards/`` package rather than a user-level ``~/.agents/skills/guards/scripts``, and fails open
    (``None``) when the sibling is absent."""
    global_scripts = tmp_path / ".agents" / "skills" / "guards" / "scripts"
    global_scripts.mkdir(parents=True)
    (global_scripts / "_guard_common.py").write_text("# stale global copy\n")

    repo = tmp_path / "dev" / "repo"
    hooks = repo / "guards-hooks" / "hooks"
    hooks.mkdir(parents=True)
    sibling = repo / "guards" / "skills" / "guards" / "scripts"
    sibling.mkdir(parents=True)
    (sibling / "_guard_common.py").write_text("# sibling checkout copy\n")

    assert HEAVY.guards_scripts(hooks) == sibling
    (sibling / "_guard_common.py").unlink()
    assert HEAVY.guards_scripts(hooks) is None


# --- each guard follows only its own switch, at its entry point (#4595) ---


def test_push_merge_switch_leaves_the_poll_loop_guard_on(gated):
    switch_file(gated, PUSH_OFF)
    assert HEAVY.verdict(call("sleep 60", gated))[0] == 2


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_poll_loop_switch_leaves_the_merge_guard_on(merged, forge):
    forge.set(pulls=OPEN_INTO_MAIN)
    switch_file(merged.main, POLL_OFF)
    assert run_hook(MERGE, merged, row(merged), env=forge.env)[0] == 1
    assert claude("git push origin pr", merged, dict(forge.env))[0] == 2


@pytest.mark.slow  # spawns git and the guard (coding-standards: a test that spawns a process)
def test_the_retired_line_notice_follows_the_repo_a_push_names(merged, forge, tmp_path):
    """A push run from outside the repo (``git -C <repo> push``) is judged in that repo, and so is the notice."""
    forge.set(pulls=OPEN_INTO_MAIN)
    (merged.main / "AGENTS.local.md").write_text(LOOP_OFF)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    code, err = claude(f"git -C {merged} push origin pr", elsewhere, dict(forge.env))
    assert code == 2 and "workflow.enabled" in err and "push_merge: off" in err
