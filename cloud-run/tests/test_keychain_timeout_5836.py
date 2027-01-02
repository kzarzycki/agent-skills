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


def test_keychain_timeout_backoff_shared_across_processes(tmp_path: Path) -> None:
    """F6: kills c3 (write) and c7 (read) by running each call in a fresh Python process."""
    import sys

    bindir = tmp_path / "bin"
    bindir.mkdir()
    calls = tmp_path / "calls"
    _write_exe(bindir / "security", f"echo call >> {calls}\nexec sleep 60")
    env = {
        "PATH": f"{bindir}:{os.environ.get('PATH', '')}",
        "HOME": str(tmp_path),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "USER": "tester",
    }
    snippet = (
        f"import importlib.util; spec = importlib.util.spec_from_file_location('e', {str(SCRIPT)!r}); "
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); "
        "m.sys.platform = 'darwin'; m.KEYCHAIN_TIMEOUT = 0.25; "
        "m.headers()"
    )
    lock = tmp_path / "state" / "gh-quota" / "keychain-locked"

    first = subprocess.run(
        [sys.executable, "-c", snippet], env=env, capture_output=True, text=True, check=False
    )
    assert first.returncode != 0
    assert "locked" in first.stderr.lower()
    assert lock.exists()

    second = subprocess.run(
        [sys.executable, "-c", snippet], env=env, capture_output=True, text=True, check=False
    )
    assert second.returncode != 0
    assert "ago" in second.stderr and f"rm {lock}" in second.stderr
    assert calls.read_text().splitlines() == ["call"]


def test_keychain_timeout_clears_lock_after_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F7 (c5): successful security lookup clears an expired lock file."""
    _reset_env(monkeypatch, tmp_path, "darwin")
    lock = envs._keychain_lock_file()
    lock.parent.mkdir(parents=True)
    lock.write_text(f"{time.time() - 120:.3f}\n")
    creds = json.dumps(
        {
            "claudeAiOauth": {
                "accessToken": "tok-access",
                "refreshToken": "tok-refresh",
                "expiresAt": 4_000_000_000_000,
            }
        }
    )

    def fake_run(*cmd: str, **kw: Any) -> subprocess.CompletedProcess[str]:
        if cmd[0] == "security":
            return subprocess.CompletedProcess(cmd, 0, creds, "")
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"orgId": "org_1"}), "")

    auth = envs.headers(fake_run)
    assert auth["Authorization"] == "Bearer tok-access"
    assert not lock.exists()


def test_keychain_timeout_falls_back_to_credentials_file_when_locked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F7 (c6): when keychain is locked, credentials file fallback still works."""
    _reset_env(monkeypatch, tmp_path, "darwin")
    monkeypatch.setattr(envs, "_keychain_locked_until", time.time() + 60.0)
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / ".credentials.json").write_text(
        json.dumps(
            {
                "claudeAiOauth": {
                    "accessToken": "tok-fallback",
                    "refreshToken": "tok-refresh",
                    "expiresAt": 4_000_000_000_000,
                }
            }
        )
    )

    def fake_run(*cmd: str, **kw: Any) -> subprocess.CompletedProcess[str]:
        if cmd[0] == "security":
            raise AssertionError("security must not be invoked during backoff")
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"orgId": "org_1"}), "")

    auth = envs.headers(fake_run)
    assert auth["Authorization"] == "Bearer tok-fallback"


@pytest.mark.parametrize("sig_name", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_keychain_timeout_interrupt_cleans_up_security(tmp_path: Path, sig_name: str) -> None:
    """F2 / F11: SIGINT/SIGTERM/SIGHUP during security wait leaves zero orphaned child processes."""
    import signal
    import sys

    sig = getattr(signal, sig_name)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    pidfile = tmp_path / "security.pid"
    _write_exe(bindir / "security", f"echo $$ > {pidfile}\nexec sleep 60")
    env = {
        "PATH": f"{bindir}:{os.environ.get('PATH', '')}",
        "HOME": str(tmp_path),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "USER": "tester",
    }
    snippet = (
        f"import importlib.util; spec = importlib.util.spec_from_file_location('e', {str(SCRIPT)!r}); "
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); "
        "m.sys.platform = 'darwin'; m.KEYCHAIN_TIMEOUT = 5.0; "
        "m.headers()"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", snippet],
        env=env,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and not pidfile.exists():
        time.sleep(0.02)
    assert pidfile.exists()
    sec_pid = int(pidfile.read_text().strip())

    os.killpg(proc.pid, sig)
    proc.wait(timeout=5)

    reap_deadline = time.monotonic() + 2.0
    while time.monotonic() < reap_deadline and _pid_alive(sec_pid):
        time.sleep(0.05)
    assert not _pid_alive(sec_pid), f"security child {sec_pid} orphaned on {sig_name}"


def test_keychain_timeout_concurrent_processes_do_not_stampede(tmp_path: Path) -> None:
    """F3: 24 concurrent processes serialize behind flock; peak waiting <= 1 and spawned == 1."""
    import sys

    bindir = tmp_path / "bin"
    bindir.mkdir()
    pids_file = tmp_path / "sec.pids"
    _write_exe(bindir / "security", f"echo $$ >> {pids_file}\nexec sleep 60")
    env = {
        "PATH": f"{bindir}:{os.environ.get('PATH', '')}",
        "HOME": str(tmp_path),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "USER": "tester",
    }
    snippet = (
        f"import importlib.util; spec = importlib.util.spec_from_file_location('e', {str(SCRIPT)!r}); "
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); "
        "m.sys.platform = 'darwin'; m.KEYCHAIN_TIMEOUT = 0.5; "
        "m.headers()"
    )
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", snippet],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(24)
    ]
    peak = 0
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline and any(p.poll() is None for p in procs):
        if pids_file.exists():
            pids = {int(x) for x in pids_file.read_text().split() if x.strip()}
            peak = max(peak, sum(1 for pid in pids if _pid_alive(pid)))
        time.sleep(0.05)

    for p in procs:
        _, err = p.communicate(timeout=5)
        assert p.returncode != 0
        assert "locked" in err.lower()

    assert len(pids_file.read_text().split()) == 1
    assert peak <= 1


@pytest.mark.parametrize("content", ["", "garbage\n", "nan\n", "inf\n", "9999999999\n"])
def test_keychain_timeout_ignores_invalid_or_future_timestamps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: str
) -> None:
    """F5: empty, garbage, non-finite, and future timestamps are ignored."""
    _reset_env(monkeypatch, tmp_path, "darwin")
    lock = envs._keychain_lock_file()
    lock.parent.mkdir(parents=True)
    lock.write_text(content)
    assert envs._keychain_locked_remaining() == (0.0, 0.0)


def test_keychain_timeout_exit_44_clears_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F13 (e12): exit 44 (item not found, unlocked) clears an existing lock file."""
    _reset_env(monkeypatch, tmp_path, "darwin")
    lock = envs._keychain_lock_file()
    lock.parent.mkdir(parents=True)
    lock.write_text(f"{time.time() - 120!r}\n")

    def fake_run(*cmd: str, **kw: Any) -> subprocess.CompletedProcess[str]:
        if cmd[0] == "security":
            return subprocess.CompletedProcess(cmd, 44, "", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    with pytest.raises(envs.Refused, match=r"no Claude Code login"):
        envs.headers(fake_run)
    assert not lock.exists()


def test_keychain_timeout_restores_signal_handlers() -> None:
    """F13 (e10): _run restores previous SIGTERM and SIGHUP handlers on normal exit and timeout."""
    import signal
    import sys

    def _sentinel_term(_signum: int, _frame: object) -> None:
        pass

    def _sentinel_hup(_signum: int, _frame: object) -> None:
        pass

    prev_term = signal.signal(signal.SIGTERM, _sentinel_term)
    prev_hup = signal.signal(signal.SIGHUP, _sentinel_hup)
    try:
        envs._run(sys.executable, "-c", "pass", timeout=2.0)
        assert signal.getsignal(signal.SIGTERM) is _sentinel_term
        assert signal.getsignal(signal.SIGHUP) is _sentinel_hup

        with pytest.raises(subprocess.TimeoutExpired):
            envs._run(sys.executable, "-c", "import time; time.sleep(10)", timeout=0.1)
        assert signal.getsignal(signal.SIGTERM) is _sentinel_term
        assert signal.getsignal(signal.SIGHUP) is _sentinel_hup
    finally:
        signal.signal(signal.SIGTERM, prev_term)
        signal.signal(signal.SIGHUP, prev_hup)


def test_keychain_timeout_run_in_worker_thread_skips_signal_install() -> None:
    """F13 (e13): _run with timeout works from a non-main thread without installing signal handlers."""
    import sys
    import threading

    errors: list[Exception] = []

    def worker() -> None:
        try:
            done = envs._run(sys.executable, "-c", "print('ok')", timeout=2.0)
            assert done.stdout.strip() == "ok"
        except (ValueError, AssertionError, OSError, subprocess.SubprocessError) as exc:
            errors.append(exc)

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join(timeout=5.0)
    assert not errors, f"worker thread raised: {errors!r}"


def test_keychain_timeout_flock_wait_is_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F12: a held probe flock (e.g. suspended holder) times out cleanly instead of blocking forever."""
    import fcntl

    _reset_env(monkeypatch, tmp_path, "darwin")
    monkeypatch.setattr(envs, "KEYCHAIN_TIMEOUT", 0.2)
    lock = envs._keychain_lock_file()
    probe_lock = Path(f"{lock}.probe.lock")
    probe_lock.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(probe_lock, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        start = time.monotonic()
        with pytest.raises(envs.Refused, match=r"(?i)locked.*another keychain probe"):
            envs.headers()
        elapsed = time.monotonic() - start
        assert elapsed < 3.0, f"flock wait took {elapsed:.2f}s"
    finally:
        os.close(fd)


def test_keychain_timeout_honours_small_clock_jitter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F18 (s23/e23): a timestamp 0.5s ahead is within the 1s jitter allowance and still backs off."""
    _reset_env(monkeypatch, tmp_path, "darwin")
    lock = envs._keychain_lock_file()
    lock.parent.mkdir(parents=True)
    lock.write_text(f"{time.time() + 0.5!r}\n")
    remaining, _age = envs._keychain_locked_remaining()
    assert remaining > 0.0


def test_keychain_timeout_preserves_ignored_sighup(tmp_path: Path) -> None:
    """F17: SIGHUP set to SIG_IGN (e.g. under nohup) must not be overridden during security wait."""
    import signal
    import sys

    bindir = tmp_path / "bin"
    bindir.mkdir()
    pidfile = tmp_path / "security.pid"
    _write_exe(bindir / "security", f"echo $$ > {pidfile}\nsleep 0.3\nexit 0")
    env = {
        "PATH": f"{bindir}:{os.environ.get('PATH', '')}",
        "HOME": str(tmp_path),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "USER": "tester",
    }
    snippet = (
        "import signal, importlib.util\n"
        "signal.signal(signal.SIGHUP, signal.SIG_IGN)\n"
        f"spec = importlib.util.spec_from_file_location('e', {str(SCRIPT)!r})\n"
        "m = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(m)\n"
        "m.sys.platform = 'darwin'\n"
        "m.KEYCHAIN_TIMEOUT = 2.0\n"
        "try:\n"
        "    m.headers()\n"
        "except m.Refused:\n"
        "    pass\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", snippet],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and not pidfile.exists():
        time.sleep(0.02)
    assert pidfile.exists(), "security stub never started"
    os.killpg(proc.pid, signal.SIGHUP)
    proc.communicate(timeout=5)
    assert proc.returncode == 0, f"expected 0 under SIG_IGN SIGHUP, got {proc.returncode}"


def test_keychain_timeout_queued_unlocked_probes_make_progress(tmp_path: Path) -> None:
    """F16: unlocked probes taking longer in total than timeout+1s do not fail as locked while making progress."""
    import sys

    bindir = tmp_path / "bin"
    bindir.mkdir()
    _write_exe(bindir / "security", "sleep 0.2\nexit 0")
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
    env = {
        "PATH": f"{bindir}:{os.environ.get('PATH', '')}",
        "HOME": str(tmp_path),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "USER": "tester",
    }
    snippet = (
        f"import importlib.util; spec = importlib.util.spec_from_file_location('e', {str(SCRIPT)!r}); "
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); "
        "m.sys.platform = 'darwin'; m.KEYCHAIN_TIMEOUT = 0.5; "
        "m.headers(run=lambda *c, **kw: m._run(*c, **kw))"
    )
    # 10 * 0.2s = 2.0s > timeout + 1.0s (1.5s)
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", snippet],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(10)
    ]
    for p in procs:
        _, err = p.communicate(timeout=15)
        assert "locked" not in err.lower(), f"unlocked busy keychain falsely reported locked: {err}"
