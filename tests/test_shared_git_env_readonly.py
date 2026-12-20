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
