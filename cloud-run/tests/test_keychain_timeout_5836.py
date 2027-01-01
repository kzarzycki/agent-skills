"""#5836: bound macOS Keychain lookups in claude_environments.py with a timeout and locked-keychain backoff."""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/cloud-run/scripts/claude_environments.py"
spec = importlib.util.spec_from_file_location("claude_environments_5836", SCRIPT)
assert spec and spec.loader
envs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(envs)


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


def _reset_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str) -> None:
    monkeypatch.setattr(envs, "_keychain_locked_until", 0.0)
    monkeypatch.setattr(envs, "KEYCHAIN_TIMEOUT", 0.25)
    monkeypatch.setattr(envs, "KEYCHAIN_BACKOFF", 60.0)
    monkeypatch.setattr(envs.sys, "platform", platform)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("USER", "tester")


def test_keychain_timeout_kills_hanging_security_and_raises_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _reset_env(monkeypatch, tmp_path, "darwin")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    pidfile = tmp_path / "security.pid"
    _write_exe(bindir / "security", f"echo $$ > {pidfile}\nexec sleep 60")
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ.get('PATH', '')}")

    start = time.monotonic()
    with pytest.raises(envs.Refused, match=r"(?i)keychain.*locked|locked.*keychain"):
        envs.headers()
    elapsed = time.monotonic() - start
    assert elapsed < 3.0

    pid = int(pidfile.read_text().strip())
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline and _pid_alive(pid):
        time.sleep(0.05)
    assert not _pid_alive(pid), f"hanging security process {pid} was not terminated"


def test_keychain_timeout_backoff_stops_retry_storm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _reset_env(monkeypatch, tmp_path, "darwin")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    calls = tmp_path / "calls"
    _write_exe(bindir / "security", f"echo call >> {calls}\nexec sleep 60")
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ.get('PATH', '')}")

    with pytest.raises(envs.Refused, match=r"(?i)locked"):
        envs.headers()

    for _ in range(3):
        start = time.monotonic()
        with pytest.raises(envs.Refused, match=r"(?i)locked"):
            envs.headers()
        assert time.monotonic() - start < 0.5

    assert calls.read_text().splitlines() == ["call"]


def test_keychain_timeout_exit_36_marks_locked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _reset_env(monkeypatch, tmp_path, "darwin")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    calls = tmp_path / "calls"
    _write_exe(bindir / "security", f"echo call >> {calls}\nexit 36")
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ.get('PATH', '')}")

    with pytest.raises(envs.Refused, match=r"(?i)locked"):
        envs.headers()
    with pytest.raises(envs.Refused, match=r"(?i)locked"):
        envs.headers()

    assert calls.read_text().splitlines() == ["call"]


def test_keychain_timeout_skipped_on_linux(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _reset_env(monkeypatch, tmp_path, "linux")
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / ".credentials.json").write_text(
        json.dumps(
            {
                "claudeAiOauth": {
                    "accessToken": "tok-access",
                    "refreshToken": "tok-refresh",
                    "expiresAt": 4_000_000_000_000,
                }
            }
        )
    )
    called: list[tuple[str, ...]] = []

    def fake_run(*cmd: str, **kw: Any) -> subprocess.CompletedProcess[str]:
        called.append(cmd)
        if cmd[0] == "security":
            raise AssertionError("security must not be invoked on linux")
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"orgId": "org_1"}), "")

    auth = envs.headers(fake_run)
    assert auth["Authorization"] == "Bearer tok-access"
    assert all(c[0] != "security" for c in called)
