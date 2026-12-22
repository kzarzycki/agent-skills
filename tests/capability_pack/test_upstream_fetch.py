from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from capability_pack import qualify
from capability_pack.qualify import ConfigurationError, QualificationError

FIXTURE_UPSTREAM = Path(__file__).parents[1] / "fixtures" / "upstreams" / "mattpocock-skills"


def _remote(tmp_path: Path) -> Path:
    remote = tmp_path / "remote"
    shutil.copytree(FIXTURE_UPSTREAM, remote)
    subprocess.run(["git", "init", "--quiet", "-b", "main", str(remote)], check=True)
    subprocess.run(["git", "-C", str(remote), "add", "-A"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(remote),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit",
            "--quiet",
            "-m",
            "upstream",
        ],
        check=True,
    )
    return remote


def _stage(tmp_path: Path, url: str, skills: int = 3) -> Path:
    stage = tmp_path / "stage"
    stage.mkdir()
    git = {
        "url": url,
        "ref": "origin/main",
    }  # one mapping, dumped as YAML aliases like the real manifest
    config = {
        "apiVersion": "vendir.k14s.io/v1alpha1",
        "kind": "Config",
        "directories": [
            {
                "path": f"skills/s{n}",
                "contents": [{"path": ".", "git": git}],
            }
            for n in range(skills)
        ],
    }
    (stage / "vendir.yml").write_text(yaml.safe_dump(config, sort_keys=False))
    return stage


def _bin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, vendir: str) -> Path:
    """A ``git`` that logs its arguments before running the real one, and a fake ``vendir``."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    real_git = subprocess.run(
        ["which", "git"], check=True, capture_output=True, text=True
    ).stdout.strip()
    log = tmp_path / "git.log"
    quoted = shlex.quote
    (bin_dir / "git").write_text(
        f'#!/bin/sh\necho "$*" >> {quoted(str(log))}\nexec {quoted(real_git)} "$@"\n'
    )
    (bin_dir / "vendir").write_text(vendir)
    for tool in ("git", "vendir"):
        (bin_dir / tool).chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{Path(real_git).parent}:/usr/bin:/bin")
    return log


def test_sync_fetches_the_upstream_once_for_every_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = _remote(tmp_path)
    stage = _stage(tmp_path, str(remote))
    seen = tmp_path / "seen.yml"
    git_log = _bin(
        tmp_path,
        monkeypatch,
        f'#!/bin/sh\nstage="$3"\ncp "$stage/vendir.yml" {shlex.quote(str(seen))}\n',
    )
    before = (stage / "vendir.yml").read_text()

    qualify._sync_manifest(stage, "update")

    clones = [line for line in git_log.read_text().splitlines() if line.startswith("clone ")]
    assert len(clones) == 1 and str(remote) in clones[0], clones
    urls = {
        content["git"]["url"]
        for directory in yaml.safe_load(seen.read_text())["directories"]
        for content in directory["contents"]
    }
    assert len(urls) == 1 and str(remote) not in urls
    assert (stage / "vendir.yml").read_text() == before


def test_sync_timeout_reads_qualify_timeout_and_names_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stage = _stage(tmp_path, str(_remote(tmp_path)))
    _bin(tmp_path, monkeypatch, "#!/bin/sh\nsleep 5\n")
    monkeypatch.setenv("QUALIFY_TIMEOUT", "1")

    with pytest.raises(
        QualificationError, match="vendir sync timed out after 1 seconds.*QUALIFY_TIMEOUT"
    ):
        qualify._sync_manifest(stage, "update")


@pytest.mark.parametrize("value", ["0", "-5", "soon"])
def test_a_timeout_that_is_no_whole_number_of_seconds_is_refused(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("QUALIFY_TIMEOUT", value)

    with pytest.raises(ConfigurationError, match="QUALIFY_TIMEOUT"):
        qualify._timeout()


def test_package_tests_default_to_300_seconds_and_read_qualify_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "tests").mkdir()
    limits = []

    def timing_out(*args, timeout, **kwargs):
        limits.append(timeout)
        raise subprocess.TimeoutExpired(args[0], timeout)

    monkeypatch.setattr(qualify.subprocess, "run", timing_out)
    monkeypatch.delenv("QUALIFY_TIMEOUT", raising=False)
    with pytest.raises(QualificationError, match="after 300 seconds.*QUALIFY_TIMEOUT"):
        qualify._run_package_tests(tmp_path)
    monkeypatch.setenv("QUALIFY_TIMEOUT", "900")
    with pytest.raises(QualificationError, match="after 900 seconds"):
        qualify._run_package_tests(tmp_path)

    assert limits == [300, 900]


def test_clean_git_env_strips_repo_local_vars_and_keeps_others() -> None:
    sample = {
        "PATH": "/usr/bin:/bin",
        "QUALIFY_TIMEOUT": "120",
        "GIT_AUTHOR_NAME": "Tester",
        "GIT_DIR": "/repo/.git/worktrees/wt",
        "GIT_WORK_TREE": "/repo-wt",
        "GIT_COMMON_DIR": "/repo/.git",
        "GIT_INDEX_FILE": "/repo/.git/worktrees/wt/index",
        "GIT_PREFIX": "subdir/",
    }

    cleaned = qualify._clean_git_env(sample)

    assert cleaned == {
        "PATH": "/usr/bin:/bin",
        "QUALIFY_TIMEOUT": "120",
        "GIT_AUTHOR_NAME": "Tester",
    }


def test_git_local_env_vars_falls_back_when_git_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    qualify._git_local_env_vars.cache_clear()
    try:

        def fail(*args, **kwargs):
            raise OSError("git unavailable")

        monkeypatch.setattr(qualify.subprocess, "run", fail)
        assert qualify._git_local_env_vars() == qualify._FALLBACK_GIT_LOCAL_ENV_VARS
    finally:
        qualify._git_local_env_vars.cache_clear()


def _linked_worktree_git_dir(tmp_path: Path) -> Path:
    """Create a real repo with an ``origin`` remote and a linked worktree; return the worktree's GIT_DIR."""
    repo = tmp_path / "caller-repo"
    subprocess.run(["git", "init", "--quiet", "-b", "main", str(repo)], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "remote", "add", "origin", "https://example.invalid/repo.git"],
        check=True,
    )
    (repo / "README.md").write_text("hi\n")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit",
            "--quiet",
            "-m",
            "init",
        ],
        check=True,
    )
    worktree = tmp_path / "caller-worktree"
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "--quiet", "-b", "wt", str(worktree)],
        check=True,
    )
    git_dir = subprocess.run(
        ["git", "-C", str(worktree), "rev-parse", "--absolute-git-dir"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return Path(git_dir)


def test_sync_manifest_isolates_vendir_from_hook_git_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = _remote(tmp_path)
    stage = _stage(tmp_path, str(remote), skills=1)
    worktree_git_dir = _linked_worktree_git_dir(tmp_path)
    vendir_clone = tmp_path / "vendir-clone"
    env_dump = tmp_path / "vendir-env.txt"
    # Simulate vendir's own `git init` + `git remote add origin` inside a temp dir, which fails
    # with "remote origin already exists" if the caller hook's GIT_DIR leaks into vendir.
    _bin(
        tmp_path,
        monkeypatch,
        "#!/bin/sh\n"
        "set -eu\n"
        f"env > {shlex.quote(str(env_dump))}\n"
        f"mkdir -p {shlex.quote(str(vendir_clone))}\n"
        f"git -C {shlex.quote(str(vendir_clone))} init --quiet\n"
        f"git -C {shlex.quote(str(vendir_clone))} remote add origin {shlex.quote(str(remote))}\n",
    )
    monkeypatch.setenv("GIT_DIR", str(worktree_git_dir))
    monkeypatch.setenv("GIT_COMMON_DIR", str(worktree_git_dir.parents[1]))
    monkeypatch.setenv("GIT_PREFIX", "")

    qualify._sync_manifest(stage, "update")

    seen_keys = {line.split("=", 1)[0] for line in env_dump.read_text().splitlines() if "=" in line}
    assert "GIT_DIR" not in seen_keys
    assert "GIT_COMMON_DIR" not in seen_keys
    assert "GIT_PREFIX" not in seen_keys


def test_real_vendir_sync_succeeds_with_linked_worktree_git_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if shutil.which("vendir") is None:
        pytest.skip("vendir not installed")
    remote = _remote(tmp_path)
    stage = _stage(tmp_path, str(remote), skills=1)
    worktree_git_dir = _linked_worktree_git_dir(tmp_path)
    monkeypatch.setenv("GIT_DIR", str(worktree_git_dir))
    monkeypatch.setenv("GIT_COMMON_DIR", str(worktree_git_dir.parents[1]))
    monkeypatch.setenv("GIT_PREFIX", "")

    qualify._sync_manifest(stage, "update")

    assert (stage / "vendir.lock.yml").is_file()
    assert (stage / "skills" / "s0").is_dir()


def test_reconcile_inventory_ignores_hook_git_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = _remote(tmp_path)
    stage = tmp_path / "stage"
    stage.mkdir()
    config = {
        "apiVersion": "vendir.k14s.io/v1alpha1",
        "kind": "Config",
        "directories": [
            {
                "path": "skills/alpha",
                "contents": [
                    {
                        "path": ".",
                        "git": {"url": str(remote), "ref": "origin/main"},
                        "newRootPath": "skills/engineering/alpha",
                    }
                ],
            }
        ],
    }
    worktree_git_dir = _linked_worktree_git_dir(tmp_path)
    monkeypatch.setenv("GIT_DIR", str(worktree_git_dir))
    monkeypatch.setenv("GIT_COMMON_DIR", str(worktree_git_dir.parents[1]))

    updated, _ = qualify._reconcile_inventory(
        stage, config, owned=(), skills_path="skills/engineering"
    )

    paths = {directory["path"] for directory in updated["directories"]}
    assert "skills/alpha" in paths
    assert "skills/setup-matt-pocock-skills" in paths
