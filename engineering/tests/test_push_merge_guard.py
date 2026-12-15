"""The gatekeeper's push_merge_guard.py, as a PreToolUse hook, refuses a push of a merge of the base into a PR branch
that merges cleanly, and allows one that resolved a conflict or carries the bypass (#2602, #3615)."""

import ast
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "gatekeeper"
    / "skills"
    / "gatekeeper"
    / "scripts"
    / "push_merge_guard.py"
)
spec = importlib.util.spec_from_file_location("push_merge_guard", SCRIPT)
assert spec and spec.loader
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
        text=True,
    )


def commit(repo, name, text):
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", f"{name} {text}")


def ask(repo, command):
    return guard.verdict(
        {"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": command}}
    )


def _make_base_repo(repo: Path, conflict: bool) -> Path:
    """A loop repo on PR branch ``pr`` behind ``origin/main``, with a non-base ``worker`` branch
    and a remote-only ``origin/pr2`` branch."""
    repo.mkdir(parents=True)
    (repo / ".gatekeeper.yml").write_text("checks:\n  gate: mise run check\n")
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    commit(repo, "shared.txt", "base\n")
    git(repo, "add", ".gatekeeper.yml")
    git(repo, "commit", "-q", "-m", "loop")
    git(repo, "checkout", "-q", "-b", "pr")
    commit(repo, "shared.txt" if conflict else "mine.txt", "pr\n")
    git(repo, "checkout", "-q", "-b", "worker")
    commit(repo, "worker.txt", "work\n")
    git(repo, "checkout", "-q", "main")
    commit(repo, "shared.txt" if conflict else "theirs.txt", "main\n")
    git(repo, "update-ref", "refs/remotes/origin/main", "main")
    git(repo, "update-ref", "refs/remotes/origin/pr2", "pr")
    git(repo, "update-ref", "refs/remotes/origin/worker", "worker")
    git(repo, "checkout", "-q", "pr")
    # Leave FETCH_HEAD pointing at worker so FETCH_HEAD tests prove fetch tracking is exercised
    worker_sha = git(repo, "rev-parse", "worker").stdout.strip()
    (repo / ".git" / "FETCH_HEAD").write_text(f"{worker_sha}\t\tbranch 'worker' of origin\n")
    return repo


@pytest.fixture(scope="session")
def pre_merge_templates(tmp_path_factory):
    root = tmp_path_factory.mktemp("push_merge_guard_repos")
    return {
        False: _make_base_repo(root / "clean", False),
        True: _make_base_repo(root / "conflict", True),
    }


@pytest.fixture
def make_pre_merge_repo(pre_merge_templates, tmp_path):
    def _copy(conflict: bool = False, name: str | None = None) -> Path:
        dst = tmp_path / (name or ("conflict_pre" if conflict else "clean_pre"))
        shutil.copytree(pre_merge_templates[conflict], dst)
        return dst

    return _copy


def repo_with_base_merge(make_pre_merge_repo, conflict: bool) -> Path:
    """A loop repo whose branch has already merged main; clean unless ``conflict``."""
    repo = make_pre_merge_repo(conflict, name="conflict" if conflict else "clean")
    if conflict:
        subprocess.run(
            ["git", "-C", str(repo), "merge", "-q", "main"], capture_output=True, check=False
        )
        (repo / "shared.txt").write_text("resolved\n")
        git(repo, "add", "shared.txt")
        git(repo, "commit", "-q", "-m", "merge main")
    else:
        git(repo, "merge", "-q", "--no-edit", "main")
    return repo


def test_the_hook_parses_on_python_3_9():
    """It runs on the consumer's own ``python3`` (macOS ships 3.9), not this repo's 3.14."""
    ast.parse(SCRIPT.read_text(), feature_version=(3, 9))


@pytest.mark.parametrize(
    "conflict, command, refused",
    [
        (False, "git push origin pr", True),
        (False, "git -C {repo} push", True),
        (False, "LOOP_MERGE_MAIN=land-reported-conflict git push origin pr", False),
        (False, "git status", False),
        (False, "git push --delete origin pr", False),
        (True, "git push origin pr", False),
    ],
)
def test_push_of_a_base_merge(make_pre_merge_repo, conflict, command, refused):
    repo = repo_with_base_merge(make_pre_merge_repo, conflict)
    got = ask(repo, command.format(repo=repo))
    assert (got[0] == 2) is refused
    if refused:
        assert "land" in got[1] and "LOOP_MERGE_MAIN" in got[1]
        assert "reset to the commit before it" in got[1]
        assert "text conflict" in got[1] and "failing check" in got[1]


def test_clean_merge_with_semantic_fix_in_merge_commit_is_allowed(make_pre_merge_repo):
    """A merge commit whose tree differs from the bare mechanical merge (fixing a check failure
    with no text conflict) is allowed (#3660)."""
    repo = make_pre_merge_repo(False)
    git(repo, "merge", "-q", "--no-commit", "--no-ff", "main")
    (repo / "mine.txt").write_text("fixed for merged tree\n")
    git(repo, "add", "mine.txt")
    git(repo, "commit", "-q", "-m", "merge main and adapt to base change")
    assert ask(repo, "git push origin pr")[0] == 0


def test_a_push_that_is_no_merge_passes(make_pre_merge_repo):
    repo = repo_with_base_merge(make_pre_merge_repo, False)
    git(repo, "reset", "-q", "--hard", "HEAD^1")
    assert ask(repo, "git push origin pr")[0] == 0


def test_the_base_is_the_branch_origin_names_over_a_stale_origin_head(stale_head):
    """A clone's recorded origin/HEAD says main, origin says trunk: a clean merge of trunk is refused (#3197)."""
    repo = stale_head.repo  # gated: each branch of its origin holds a .gatekeeper.yml
    stale_head.git(repo, "switch", "-qc", "pr", "origin/main")
    (repo / "mine.txt").write_text("pr\n")
    stale_head.git(repo, "add", "-A")
    stale_head.git(repo, "commit", "-qm", "pr")
    stale_head.git(repo, "merge", "-q", "--no-edit", "origin/trunk")
    assert guard.base_ref(repo) == "origin/trunk"
    assert ask(repo, "git push origin pr")[0] == 2
    stale_head.cut()  # origin unreachable: the recorded one answers, whichever branch it names
    assert guard.base_ref(repo) == "origin/main"
    stale_head.git(repo, "remote", "set-head", "origin", "trunk")
    assert guard.base_ref(repo) == "origin/trunk"


@pytest.mark.parametrize(
    "conflict, command, refused",
    [
        # Chained clean merges that must be refused
        (False, "git merge origin/main && git push origin pr", True),
        (False, "git merge --no-edit main && git push", True),
        (False, "git -C {repo} merge origin/main && git -C {repo} push origin pr", True),
        (False, "git fetch origin main && git merge FETCH_HEAD && git push origin pr", True),
        (False, "git fetch origin +main && git merge FETCH_HEAD && git push origin pr", True),
        (
            False,
            "git fetch origin +refs/heads/main:refs/remotes/origin/main && git merge FETCH_HEAD && git push origin pr",
            True,
        ),
        (
            False,
            "git fetch --recurse-submodules origin main && git merge FETCH_HEAD && git push origin pr",
            True,
        ),
        (False, "git pull origin main && git push origin pr", True),
        (False, "git pull origin +main && git push origin pr", True),
        (False, "git pull origin pr2 main && git push origin pr", True),
        (False, "git pull origin pr2 +main && git push origin pr", True),
        (
            False,
            "git pull origin +refs/heads/main:refs/remotes/origin/main && git push origin pr",
            True,
        ),
        (False, "git pull --recurse-submodules origin main && git push origin pr", True),
        (False, "git pull --depth 1 origin main && git push origin pr", True),
        (False, "git pull --rebase=false origin main && git push origin pr", True),
        (False, "bash -c 'git merge origin/main && git push origin pr'", True),
        (False, "git merge origin/main && cd docs && git push origin pr", True),
        (False, "git merge origin/main && bash -c 'git push origin pr'", True),
        (
            False,
            "bash -c 'export LOOP_MERGE_MAIN=x' && git merge origin/main && git push origin pr",
            True,
        ),
        # Bypasses (on push, on merge, on pull, exported, exported into nested shell)
        (False, "git merge origin/main && LOOP_MERGE_MAIN=land-conflict git push origin pr", False),
        (False, "LOOP_MERGE_MAIN=land-conflict git merge origin/main && git push origin pr", False),
        (False, "LOOP_MERGE_MAIN=land-conflict git pull origin main && git push origin pr", False),
        (False, "export LOOP_MERGE_MAIN=land-conflict && git merge origin/main && git push", False),
        (
            False,
            "export LOOP_MERGE_MAIN=land-conflict && bash -c 'git merge origin/main && git push'",
            False,
        ),
        # Non-refused merges, pulls, resets, aborts, deletes, non-base targets, and conflicts
        (False, "git merge origin/main", False),
        (False, "git merge --ff-only origin/main && git push origin pr", False),
        (False, "git merge origin/main && git merge --abort && git push origin pr", False),
        (False, "git merge --continue && git push origin pr", False),
        (False, "git merge --quit && git push origin pr", False),
        (False, "git pull --ff-only origin main && git push origin pr", False),
        (False, "git pull --rebase origin main && git push origin pr", False),
        (False, "git pull --rebase=merges origin main && git push origin pr", False),
        (False, "git pull -r origin main && git push origin pr", False),
        (False, "git pull && git push origin pr", False),
        (False, "git pull origin worker && git push origin pr", False),
        (False, "git fetch origin worker && git merge FETCH_HEAD && git push origin pr", False),
        (False, "git merge FETCH_HEAD && git push origin pr", False),
        (False, "git fetch origin && git merge FETCH_HEAD && git push origin pr", False),
        (False, "git merge origin/main && git push --delete origin pr", False),
        (False, "git merge origin/main && git checkout worker && git push origin worker", False),
        (False, "git merge origin/main && git reset --hard HEAD^1 && git push origin pr", False),
        (True, "git merge origin/main && git push origin pr", False),
        (True, "git pull origin main && git push origin pr", False),
        (True, "git fetch origin main && git merge FETCH_HEAD && git push origin pr", False),
    ],
)
def test_chained_base_merge_and_push_is_refused_unless_conflicted_or_bypassed(
    make_pre_merge_repo, conflict, command, refused
):
    repo = make_pre_merge_repo(conflict)
    got = ask(repo, command.format(repo=repo))
    assert (got[0] == 2) is refused
    if refused:
        assert "Drop the merge" in got[1]
        assert "reset to the commit before it" not in got[1]
        assert "text conflict" in got[1] and "failing check" in got[1]


def test_fetch_head_from_earlier_base_fetch_or_base_tracking_upstream_is_refused(
    make_pre_merge_repo,
):
    repo = make_pre_merge_repo(False)
    main_sha = git(repo, "rev-parse", "origin/main").stdout.strip()
    (repo / ".git" / "FETCH_HEAD").write_text(f"{main_sha}\t\tbranch 'main' of origin\n")
    assert ask(repo, "git merge FETCH_HEAD && git push origin pr")[0] == 2

    # When the branch tracks origin/main, a bare `git fetch origin` writes origin/main into FETCH_HEAD
    git(repo, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
    git(repo, "config", "branch.pr.remote", "origin")
    git(repo, "config", "branch.pr.merge", "refs/heads/main")
    # Reset FETCH_HEAD to worker so the refusal proves `git fetch origin` tracked base via upstream
    worker_sha = git(repo, "rev-parse", "worker").stdout.strip()
    (repo / ".git" / "FETCH_HEAD").write_text(f"{worker_sha}\t\tbranch 'worker' of origin\n")
    assert ask(repo, "git fetch origin && git merge FETCH_HEAD && git push origin pr")[0] == 2

    # Stale FETCH_HEAD pointing at an older commit already in `pr` must still refuse after `git fetch origin main` (m17)
    old_main_sha = git(repo, "rev-parse", "pr~1").stdout.strip()
    (repo / ".git" / "FETCH_HEAD").write_text(f"{old_main_sha}\t\tbranch 'main' of origin\n")
    assert ask(repo, "git fetch origin main && git merge FETCH_HEAD && git push origin pr")[0] == 2

    # Stale FETCH_HEAD pointing at `origin/main` must still allow after `git fetch origin worker` (m22)
    (repo / ".git" / "FETCH_HEAD").write_text(f"{main_sha}\t\tbranch 'main' of origin\n")
    assert (
        ask(repo, "git fetch origin worker && git merge FETCH_HEAD && git push origin pr")[0] == 0
    )


def test_chained_worktree_merge_and_push_refused_for_explicit_basename_and_branch_flags(
    make_pre_merge_repo, tmp_path
):
    """Creating a worktree on a PR branch, merging origin/main, and pushing in one Bash call is refused (#3615)."""
    repo = make_pre_merge_repo(False)
    git(repo, "checkout", "-q", "main")

    # Explicit branch argument
    wt = tmp_path / "wt-pr"
    assert (
        ask(repo, f"git worktree add {wt} pr && cd {wt} && git merge origin/main && git push")[0]
        == 2
    )
    # Basename matches existing branch `pr` (no explicit branch arg)
    wt_named = tmp_path / "named" / "pr"
    assert (
        ask(
            repo,
            f"git worktree add {wt_named} && cd {wt_named} && git merge origin/main && git push",
        )[0]
        == 2
    )
    # `-B <new-branch>` valued option before worktree path
    wt_b = tmp_path / "wt-b"
    assert (
        ask(
            repo,
            f"git worktree add -B prx {wt_b} pr && cd {wt_b} && git merge origin/main && git push",
        )[0]
        == 2
    )
    # Bypass works in the chained worktree command
    assert (
        ask(
            repo,
            f"git worktree add {wt} pr && cd {wt} && git merge origin/main && "
            "LOOP_MERGE_MAIN=land-conflict git push origin pr",
        )[0]
        == 0
    )
    # Conflicted branch in a worktree is allowed
    conflict_repo = make_pre_merge_repo(True)
    git(conflict_repo, "checkout", "-q", "main")
    wt_c = tmp_path / "wt-conflict"
    assert (
        ask(
            conflict_repo,
            f"git worktree add {wt_c} pr && cd {wt_c} && git merge origin/main && git push",
        )[0]
        == 0
    )


def test_chained_checkout_handles_pr_main_behind_origin_and_remote_dwim_branches(
    make_pre_merge_repo,
):
    repo = make_pre_merge_repo(False)
    git(repo, "checkout", "-q", "main")

    # Switching to pr then merging origin/main and pushing is refused
    assert ask(repo, "git checkout pr && git merge origin/main && git push")[0] == 2
    # DWIM checkout of remote-only clean branch `origin/pr2` is refused
    assert ask(repo, "git checkout pr2 && git merge origin/main && git push")[0] == 2
    # Unresolvable branch after a fetch fails open (does not refuse without merge-tree)
    assert (
        ask(
            repo,
            "git fetch origin nonexistent && git checkout nonexistent && "
            "git merge origin/main && git push",
        )[0]
        == 0
    )

    # Local `main` behind `origin/main` is still on the base branch, so merging origin/main is allowed
    commit(repo, "ahead.txt", "ahead\n")
    git(repo, "update-ref", "refs/remotes/origin/main", "main")
    git(repo, "reset", "-q", "--hard", "HEAD^1")
    assert ask(repo, "git merge origin/main && git push origin main")[0] == 0

    # Local `main` diverged from `origin/main` (unpushed commit on main) is also on the base branch
    commit(repo, "local_main.txt", "diverged\n")
    assert ask(repo, "git merge origin/main && git push origin main")[0] == 0
    assert ask(repo, "git pull origin main && git push origin main")[0] == 0

    # Starting on PR branch `pr` and chaining checkout of diverged `main` pins `branch_head in base_names` (#3625)
    git(repo, "checkout", "-q", "pr")
    assert ask(repo, "git checkout main && git merge origin/main && git push origin main")[0] == 0
    git(repo, "checkout", "-q", "main")

    # Detached HEAD behind `origin/main` is still an ancestor of the base branch (m13)
    git(repo, "checkout", "-q", "--detach", "origin/main~1")
    assert ask(repo, "git merge origin/main && git push origin HEAD:main")[0] == 0

    # Conflicted DWIM branch after a fetch is allowed
    conflict_repo = make_pre_merge_repo(True)
    git(conflict_repo, "checkout", "-q", "main")
    assert (
        ask(
            conflict_repo,
            "git fetch origin pr2 && git checkout pr2 && git merge origin/main && git push",
        )[0]
        == 0
    )


def test_chained_merge_of_non_base_branch_or_different_repo_is_allowed(make_pre_merge_repo):
    repo = make_pre_merge_repo(False)
    assert ask(repo, "git merge worker && git push origin pr")[0] == 0

    other = make_pre_merge_repo(False, name="other")
    assert ask(repo, f"git merge origin/main && git -C {other} push origin pr")[0] == 0


@pytest.mark.parametrize(
    "legacy_file",
    ["docs/agents/gatekeeper.md", "docs/agents/loop.md"],
)
def test_legacy_layout_without_gatekeeper_yml_fails_closed(
    tmp_path: Path, legacy_file: str
) -> None:
    """#4188: legacy docs/agents/{gatekeeper,loop}.md without .gatekeeper.yml fails closed."""
    repo = tmp_path / "legacy"
    repo.mkdir()
    git(repo, "init", "-q")
    target = repo / legacy_file
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("# legacy\n")

    pre_push = subprocess.run(
        [sys.executable, str(SCRIPT), "--git-pre-push"],
        input=f"refs/heads/feat {'a' * 40} refs/heads/feat {'0' * 40}\n",
        capture_output=True,
        text=True,
        cwd=repo,
        check=False,
    )
    assert pre_push.returncode == 1, pre_push.stderr
    assert legacy_file in pre_push.stderr and ".gatekeeper.yml" in pre_push.stderr

    code, stderr = ask(repo, "git push origin feat")
    assert code == 2, stderr
    assert legacy_file in stderr and ".gatekeeper.yml" in stderr

    bypass_code, bypass_stderr = ask(repo, "LOOP_MERGE_MAIN=1 git push origin main")
    assert bypass_code == 2, bypass_stderr
    assert legacy_file in bypass_stderr and ".gatekeeper.yml" in bypass_stderr


def test_genuinely_ungated_repo_stays_allowed(tmp_path: Path) -> None:
    """#4188: a repo with neither .gatekeeper.yml nor legacy docs/agents/{gatekeeper,loop}.md exits 0."""
    repo = tmp_path / "ungated"
    repo.mkdir()
    git(repo, "init", "-q")
    pre_push = subprocess.run(
        [sys.executable, str(SCRIPT), "--git-pre-push"],
        input=f"refs/heads/feat {'a' * 40} refs/heads/feat {'0' * 40}\n",
        capture_output=True,
        text=True,
        cwd=repo,
        check=False,
    )
    assert pre_push.returncode == 0, pre_push.stderr
    assert ask(repo, "git push origin feat")[0] == 0
