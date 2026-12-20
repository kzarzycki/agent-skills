"""The per-worker git config and template folder every test shares are read-only, so a test that writes through git's
global config fails loudly instead of leaking into the next test (#4748, #940, #1138)."""

import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file modes")


def test_git_config_global_cannot_be_written(tmp_path: Path) -> None:
    done = subprocess.run(
        ["git", "config", "--global", "user.name", "leak"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode != 0


def test_a_new_repo_gets_no_sample_hooks_and_reads_no_user_config(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path / "r")], check=True)
    assert not list((tmp_path / "r/.git/hooks").glob("*"))
    assert os.environ["GIT_CONFIG_NOSYSTEM"] == "1"


def test_the_shared_folder_takes_no_new_file(shared_git_env: Path) -> None:
    with pytest.raises(PermissionError):
        (shared_git_env / "leak").write_text("x")
    with pytest.raises(PermissionError):
        (shared_git_env / "gitconfig").write_text("x")


def test_a_commit_leaves_no_reflog_and_one_pack_per_fetch(tmp_path: Path) -> None:
    """The shared config keeps a test repo small: no `logs/` tree, and a fetched repo's objects arrive as one pack."""
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    source, clone = tmp_path / "source", tmp_path / "clone"
    subprocess.run(["git", "init", "-q", str(source)], check=True)
    (source / "f").write_text("x")
    subprocess.run([*git, "-C", str(source), "add", "f"], check=True)
    subprocess.run([*git, "-C", str(source), "commit", "-qm", "m"], check=True)
    subprocess.run(["git", "init", "-q", str(clone)], check=True)
    # `fetch` unpacks to loose objects below `transfer.unpackLimit`; `clone` always keeps the pack.
    subprocess.run(["git", "-C", str(clone), "fetch", "-q", str(source), "HEAD"], check=True)
    assert not (source / ".git/logs").exists()
    assert len(list((clone / ".git/objects/pack").glob("*.pack"))) == 1
