"""#5836: bound macOS Keychain lookups in the gh-quota shim and stop retry storms when locked."""

from __future__ import annotations

import os
import stat
import subprocess
import time
from pathlib import Path

import pytest

SHIM = Path(__file__).resolve().parents[1] / "skills/gh-quota/scripts/gh"


def _write_exe(path: Path, body: str) -> Path:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _setup_env(
    tmp_path: Path, os_name: str, security_body: str
) -> tuple[dict[str, str], Path, Path]:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    real_gh = tmp_path / "real" / "gh"
    real_gh.parent.mkdir()
    gh_calls = tmp_path / "gh.calls"
    sec_calls = tmp_path / "sec.calls"

    _write_exe(bindir / "uname", f"echo {os_name}")
    _write_exe(bindir / "security", f"echo call >> {sec_calls}\n{security_body}")
    _write_exe(real_gh, f'echo "$@" >> {gh_calls}\necho ok')

    env = {
        "PATH": f"{bindir}:/usr/bin:/bin",
        "HOME": str(tmp_path / "home"),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "GH_CONFIG_DIR": str(tmp_path / "gh-config"),
        "GH_QUOTA_REAL": str(real_gh),
        "GH_QUOTA_LOG": str(tmp_path / "calls.log"),
        "GH_QUOTA_KEYCHAIN_TIMEOUT": "0.25",
        "GH_QUOTA_KEYCHAIN_BACKOFF": "60",
        "GH_QUOTA_KEYCHAIN_LOCK_FILE": str(tmp_path / "state" / "keychain-locked"),
    }
    return env, sec_calls, gh_calls


def test_gh_shim_keychain_timeout_kills_hanging_security_and_backs_off(tmp_path: Path) -> None:
    pidfile = tmp_path / "security.pid"
    env, sec_calls, gh_calls = _setup_env(tmp_path, "Darwin", f"echo $$ > {pidfile}\nexec sleep 60")

    start = time.monotonic()
    first = subprocess.run(
        [str(SHIM), "api", "user"], env=env, capture_output=True, text=True, check=False
    )
    assert time.monotonic() - start < 3.0
    assert first.returncode != 0
    assert "locked" in first.stderr.lower() and "keychain" in first.stderr.lower()
    assert not gh_calls.exists()

    pid = int(pidfile.read_text().strip())
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline and _pid_alive(pid):
        time.sleep(0.05)
    assert not _pid_alive(pid), f"hanging security process {pid} was not terminated"

    start = time.monotonic()
    second = subprocess.run(
        [str(SHIM), "api", "user"], env=env, capture_output=True, text=True, check=False
    )
    assert time.monotonic() - start < 1.0
    assert second.returncode != 0
    assert "locked" in second.stderr.lower()
    assert sec_calls.read_text().splitlines() == ["call"]
    assert not gh_calls.exists()


@pytest.mark.parametrize(
    ("os_name", "extra_env", "write_hosts"),
    [
        ("Linux", {}, False),
        ("Darwin", {"GH_TOKEN": "ghp_test"}, False),
        ("Darwin", {"GITHUB_TOKEN": "ghp_test"}, False),
        ("Darwin", {}, True),
    ],
)
def test_gh_shim_keychain_timeout_bypassed_when_not_needed(
    tmp_path: Path, os_name: str, extra_env: dict[str, str], write_hosts: bool
) -> None:
    env, sec_calls, gh_calls = _setup_env(tmp_path, os_name, "exec sleep 60")
    env.update(extra_env)
    if write_hosts:
        cfg = Path(env["GH_CONFIG_DIR"])
        cfg.mkdir(parents=True)
        (cfg / "hosts.yml").write_text("github.com:\n    oauth_token: gho_plain\n")

    done = subprocess.run(
        [str(SHIM), "api", "user"], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    assert not sec_calls.exists()
    assert gh_calls.read_text().strip() == "api user"


def test_gh_shim_keychain_timeout_clears_expired_lock_when_unlocked(tmp_path: Path) -> None:
    env, sec_calls, gh_calls = _setup_env(tmp_path, "Darwin", "exit 0")
    lock = Path(env["GH_QUOTA_KEYCHAIN_LOCK_FILE"])
    lock.parent.mkdir(parents=True)
    lock.write_text(f"{time.time() - 120:.3f}\n")

    done = subprocess.run(
        [str(SHIM), "api", "user"], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    assert sec_calls.read_text().splitlines() == ["call"]
    assert gh_calls.read_text().strip() == "api user"
    assert not lock.exists()
