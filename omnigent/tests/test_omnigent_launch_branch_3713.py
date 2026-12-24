"""omnigent_agent.py: a launch dir's HEAD carries the remote branch's own name, which the cloud clones, without
moving a branch of the caller's, and a start whose branch the remote lacks is refused at once (#3713)."""

# ruff: noqa: F811  (an imported fixture is named again as each test's argument)
from __future__ import annotations

from pathlib import Path

import pytest
from test_omnigent_launch_dir import (
    bare,  # noqa: F401  (a fixture)
    checkout,
    git,
    omnigent_agent,
)

READS_CLOUD_REF_REMOTE = True  # conftest's no_origin_reads leaves the real ls-remote in place
WHO = ("-c", "user.name=t", "-c", "user.email=t@example.com")


def advance(repo: Path, branch: str) -> str:
    """One more commit on ``repo``'s ``branch``, made with no checkout; its id."""
    tree = git("rev-parse", f"{branch}^{{tree}}", cwd=repo)
    head = git(*WHO, "commit-tree", tree, "-p", branch, "-m", "more", cwd=repo)
    git("update-ref", f"refs/heads/{branch}", head, cwd=repo)
    return head


def launched(tmp_path: Path, bare: Path, branch: str = "pr-branch") -> tuple[Path, Path]:
    main = checkout(bare, tmp_path / "main")
    dest = tmp_path / "launch"
    omnigent_agent.launch_dir(f"file://{bare}", branch, "env_1", dest, here=main)
    return main, dest


def repoint(dest: Path, branch: str) -> None:
    tracking = f"refs/remotes/origin/{branch}"
    omnigent_agent.repoint(dest, "origin", f"refs/heads/{branch}", tracking, branch)


def test_a_worktree_launch_dir_sits_on_the_remote_branchs_name_and_follows_it(
    tmp_path: Path, bare: Path
) -> None:
    main, dest = launched(tmp_path, bare)
    assert git("branch", "--show-current", cwd=dest) == "pr-branch"
    assert git("branch", "--list", "launch/*", cwd=main) == ""
    tip = advance(bare, "pr-branch")
    repoint(dest, "pr-branch")
    assert git("rev-parse", "HEAD", cwd=dest) == tip  # the branch it created follows the remote
    assert omnigent_agent.cloud_target(dest, cloud_env="env_1")["cloud_ref"] == "pr-branch"


def test_the_callers_own_branch_is_never_moved_and_the_fetched_commit_is_still_recorded(
    tmp_path: Path, bare: Path
) -> None:
    main = checkout(bare, tmp_path / "main")
    git("branch", "-q", "--track", "pr-branch", "origin/main", cwd=main)  # tracks another name
    held = git("rev-parse", "pr-branch", cwd=main)
    tip = advance(bare, "pr-branch")
    dest = tmp_path / "launch"
    omnigent_agent.launch_dir(f"file://{bare}", "pr-branch", "env_1", dest, here=main)
    assert git("branch", "--show-current", cwd=dest) == "pr-branch"
    assert git("rev-parse", "pr-branch", cwd=main) == held
    assert git("config", "branch.pr-branch.merge", cwd=main) == "refs/heads/main"
    assert git("rev-parse", omnigent_agent.LAUNCH_REF, cwd=dest) == tip
    # the launch dir sends its branch's own name, not what the caller's branch tracks
    assert omnigent_agent.cloud_target(dest, cloud_env="env_1")["cloud_ref"] == "pr-branch"


def test_a_created_branch_the_caller_checked_out_since_is_left_alone(
    tmp_path: Path, bare: Path
) -> None:
    main, dest = launched(tmp_path, bare)
    other = tmp_path / "other"
    git("worktree", "add", "-q", "--force", str(other), "pr-branch", cwd=main)
    held = git("rev-parse", "HEAD", cwd=other)
    advance(bare, "pr-branch")
    repoint(dest, "pr-branch")
    assert git("rev-parse", "HEAD", cwd=other) == held
    assert git("status", "--porcelain", cwd=other) == ""


def test_repoint_moves_an_earlier_releases_launch_branch_to_the_remote_name(
    tmp_path: Path, bare: Path
) -> None:
    main, dest = launched(tmp_path, bare, "main")
    git("branch", "-q", "launch/launch", "HEAD", cwd=dest)
    git("symbolic-ref", "HEAD", "refs/heads/launch/launch", cwd=dest)
    repoint(dest, "pr-branch")
    assert git("branch", "--show-current", cwd=dest) == "pr-branch"
    assert git("branch", "--list", "launch/*", cwd=main) == ""


def test_a_launch_dir_whose_branch_the_remote_lacks_is_refused_naming_it(
    tmp_path: Path, bare: Path
) -> None:
    _, dest = launched(tmp_path, bare)
    git("update-ref", "-d", "refs/heads/pr-branch", cwd=bare)
    with pytest.raises(omnigent_agent.Fail, match="origin has no branch pr-branch"):
        omnigent_agent.cloud_target(dest, cloud_env="env_1")
