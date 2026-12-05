"""The engineering pack's PreToolUse hook refuses a push of a merge of the base into a PR branch that
merges cleanly, and allows one that resolved a conflict or carries the bypass (#2602)."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "engineering-hooks" / "hooks" / "push_merge_guard.py"
spec = importlib.util.spec_from_file_location("push_merge_guard", SCRIPT)
assert spec and spec.loader
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def git(repo, *args):
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
    )


def commit(repo, name, text):
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-m", f"{name} {text}")


def repo_with_base_merge(tmp_path, conflict):
    """A loop repo whose branch has merged main; the merge is clean unless ``conflict``."""
    repo = tmp_path / ("conflict" if conflict else "clean")
    (repo / "docs" / "agents").mkdir(parents=True)
    (repo / "docs" / "agents" / "loop.md").write_text("Cloud worker: claude\n")
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    commit(repo, "shared.txt", "base\n")
    git(repo, "add", "docs")
    git(repo, "commit", "-m", "loop")
    git(repo, "checkout", "-q", "-b", "pr")
    commit(repo, "shared.txt" if conflict else "mine.txt", "pr\n")
    git(repo, "checkout", "-q", "main")
    commit(repo, "shared.txt" if conflict else "theirs.txt", "main\n")
    git(repo, "update-ref", "refs/remotes/origin/main", "main")
    git(repo, "checkout", "-q", "pr")
    if conflict:
        subprocess.run(
            ["git", "-C", str(repo), "merge", "-q", "main"], capture_output=True, check=False
        )
        (repo / "shared.txt").write_text("resolved\n")
        git(repo, "add", "shared.txt")
        git(repo, "commit", "-m", "merge main")
    else:
        git(repo, "merge", "-q", "--no-edit", "main")
    return repo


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
def test_push_of_a_base_merge(tmp_path, conflict, command, refused):
    repo = repo_with_base_merge(tmp_path, conflict)
    got = guard.verdict(
        {
            "tool_name": "Bash",
            "cwd": str(repo),
            "tool_input": {"command": command.format(repo=repo)},
        }
    )
    assert (got[0] == 2) is refused
    if refused:
        assert "land" in got[1] and "LOOP_MERGE_MAIN" in got[1]


def test_a_push_that_is_no_merge_passes(tmp_path):
    repo = repo_with_base_merge(tmp_path, False)
    git(repo, "reset", "-q", "--hard", "HEAD^1")
    assert (
        guard.verdict({"cwd": str(repo), "tool_input": {"command": "git push origin pr"}})[0] == 0
    )


def test_the_base_is_the_branch_origin_names_over_a_stale_origin_head(stale_head):
    """A clone's recorded origin/HEAD says main, origin says trunk: a clean merge of trunk is refused (#3197)."""
    repo = stale_head.repo
    (repo / "docs" / "agents" / "loop.md").write_text("Cloud worker: claude\n")
    stale_head.git(repo, "switch", "-qc", "pr", "origin/main")
    (repo / "mine.txt").write_text("pr\n")
    stale_head.git(repo, "add", "-A")
    stale_head.git(repo, "commit", "-qm", "pr")
    stale_head.git(repo, "merge", "-q", "--no-edit", "origin/trunk")
    assert guard.base_ref(repo) == "origin/trunk"
    got = guard.verdict(
        {"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": "git push origin pr"}}
    )
    assert got[0] == 2
    stale_head.cut()  # origin unreachable: the recorded one answers, whichever branch it names
    assert guard.base_ref(repo) == "origin/main"
    stale_head.git(repo, "remote", "set-head", "origin", "trunk")
    assert guard.base_ref(repo) == "origin/trunk"


def repo_before_base_merge(tmp_path, conflict=False):
    """A loop repo on PR branch ``pr`` behind ``origin/main``, before merging ``origin/main``."""
    repo = tmp_path / ("conflict_pre" if conflict else "clean_pre")
    (repo / "docs" / "agents").mkdir(parents=True)
    (repo / "docs" / "agents" / "loop.md").write_text("Cloud worker: claude\n")
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    commit(repo, "shared.txt", "base\n")
    git(repo, "add", "docs")
    git(repo, "commit", "-m", "loop")
    git(repo, "checkout", "-q", "-b", "pr")
    commit(repo, "shared.txt" if conflict else "mine.txt", "pr\n")
    git(repo, "checkout", "-q", "main")
    commit(repo, "shared.txt" if conflict else "theirs.txt", "main\n")
    git(repo, "update-ref", "refs/remotes/origin/main", "main")
    git(repo, "checkout", "-q", "pr")
    return repo


@pytest.mark.parametrize(
    "conflict, command, refused",
    [
        (False, "git merge origin/main && git push origin pr", True),
        (False, "git merge --no-edit main && git push", True),
        (False, "git -C {repo} merge origin/main && git -C {repo} push origin pr", True),
        (False, "git fetch origin main && git merge FETCH_HEAD && git push origin pr", True),
        (False, "git pull origin main && git push origin pr", True),
        (False, "bash -c 'git merge origin/main && git push origin pr'", True),
        (False, "git merge origin/main && LOOP_MERGE_MAIN=land-conflict git push origin pr", False),
        (False, "export LOOP_MERGE_MAIN=land-conflict && git merge origin/main && git push", False),
        (False, "git merge origin/main", False),
        (False, "git merge --ff-only origin/main && git push origin pr", False),
        (False, "git merge --abort && git push origin pr", False),
        (False, "git merge --continue && git push origin pr", False),
        (False, "git pull --rebase origin main && git push origin pr", False),
        (False, "git pull -r origin main && git push origin pr", False),
        (False, "git pull && git push origin pr", False),
        (False, "git merge origin/main && git push --delete origin pr", False),
        (False, "git merge origin/main && git reset --hard HEAD^1 && git push origin pr", False),
        (True, "git merge origin/main && git push origin pr", False),
    ],
)
def test_chained_merge_and_push(tmp_path, conflict, command, refused):
    repo = repo_before_base_merge(tmp_path, conflict)
    got = guard.verdict(
        {
            "tool_name": "Bash",
            "cwd": str(repo),
            "tool_input": {"command": command.format(repo=repo)},
        }
    )
    assert (got[0] == 2) is refused


def test_chained_worktree_merge_and_push_refused(tmp_path):
    """Creating a worktree on a PR branch, merging origin/main, and pushing in one Bash call is refused (#3615)."""
    repo = repo_before_base_merge(tmp_path, conflict=False)
    git(repo, "checkout", "-q", "main")
    wt = tmp_path / "wt-pr"
    cmd = f"git worktree add {wt} pr && cd {wt} && git merge origin/main && git push origin pr"
    got = guard.verdict({"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": cmd}})
    assert got[0] == 2
    # bypass works in the chained worktree command too
    cmd_ok = (
        f"git worktree add {wt} pr && cd {wt} && git merge origin/main && "
        "LOOP_MERGE_MAIN=land-conflict git push origin pr"
    )
    assert (
        guard.verdict({"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": cmd_ok}})[0]
        == 0
    )
    # creating a worktree off a conflicted branch is allowed
    conflict_repo = repo_before_base_merge(tmp_path, conflict=True)
    git(conflict_repo, "checkout", "-q", "main")
    wt_c = tmp_path / "wt-conflict"
    cmd_c = (
        f"git worktree add {wt_c} pr && cd {wt_c} && git merge origin/main && git push origin pr"
    )
    assert (
        guard.verdict(
            {"tool_name": "Bash", "cwd": str(conflict_repo), "tool_input": {"command": cmd_c}}
        )[0]
        == 0
    )


def test_chained_checkout_pr_then_merge_and_push_refused_but_main_allowed(tmp_path):
    repo = repo_before_base_merge(tmp_path, conflict=False)
    git(repo, "checkout", "-q", "main")
    # switching to pr then merging origin/main and pushing is refused
    got = guard.verdict(
        {
            "tool_name": "Bash",
            "cwd": str(repo),
            "tool_input": {"command": "git checkout pr && git merge origin/main && git push"},
        }
    )
    assert got[0] == 2
    # merging origin/main while on main itself is allowed
    assert (
        guard.verdict(
            {
                "tool_name": "Bash",
                "cwd": str(repo),
                "tool_input": {"command": "git merge origin/main && git push origin main"},
            }
        )[0]
        == 0
    )


def test_chained_merge_of_non_base_branch_or_different_repo_allowed(tmp_path):
    repo = repo_before_base_merge(tmp_path, conflict=False)
    git(repo, "checkout", "-q", "-b", "worker", "pr")
    commit(repo, "worker.txt", "work\n")
    git(repo, "checkout", "-q", "pr")
    # merging a worker branch into pr and pushing is allowed
    assert (
        guard.verdict(
            {
                "tool_name": "Bash",
                "cwd": str(repo),
                "tool_input": {"command": "git merge worker && git push origin pr"},
            }
        )[0]
        == 0
    )
    # merging origin/main in repo but pushing in a separate repo is allowed
    other = repo_before_base_merge(tmp_path / "other", conflict=False)
    assert (
        guard.verdict(
            {
                "tool_name": "Bash",
                "cwd": str(repo),
                "tool_input": {
                    "command": f"git merge origin/main && git -C {other} push origin pr"
                },
            }
        )[0]
        == 0
    )
