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


def test_gh_shim_keychain_timeout_probes_with_w_and_discards_secret(tmp_path: Path) -> None:
    """F1 / F13 (s02): attributes-only probe exits 0 even when locked; -w must be passed and secret discarded."""
    security_body = 'case " $* " in *" -w"*) echo leaked-secret; exit 36 ;; esac\nexit 0'
    env, sec_calls, gh_calls = _setup_env(tmp_path, "Darwin", security_body)
    lock = Path(env["GH_QUOTA_KEYCHAIN_LOCK_FILE"])
    lock.parent.mkdir(parents=True)
    lock.write_text(f"{time.time() - 120:.3f}\n")

    done = subprocess.run(
        [str(SHIM), "api", "user"], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode != 0
    assert "locked" in done.stderr.lower()
    assert "leaked-secret" not in done.stdout + done.stderr
    assert sec_calls.read_text().splitlines() == ["call"]
    assert not gh_calls.exists()
    assert lock.exists()


def test_gh_shim_keychain_timeout_does_not_skip_for_other_host_plain_token(tmp_path: Path) -> None:
    """F1 sibling: plain oauth_token on another host must not bypass the github.com probe."""
    env, sec_calls, gh_calls = _setup_env(tmp_path, "Darwin", "exit 36")
    cfg = Path(env["GH_CONFIG_DIR"])
    cfg.mkdir(parents=True)
    (cfg / "hosts.yml").write_text(
        "ghe.example.com:\n    oauth_token: gho_other\ngithub.com:\n    user: tester\n"
    )

    done = subprocess.run(
        [str(SHIM), "api", "user"], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode != 0
    assert sec_calls.read_text().splitlines() == ["call"]
    assert not gh_calls.exists()


def test_gh_shim_keychain_timeout_concurrent_calls_do_not_stampede(tmp_path: Path) -> None:
    """F3: 24 concurrent callers serialize behind flock; peak waiting <= 1 and spawned == 1."""
    pids_file = tmp_path / "sec.pids"
    env, _sec_calls, gh_calls = _setup_env(
        tmp_path, "Darwin", f"echo $$ >> {pids_file}\nexec sleep 60"
    )
    env["GH_QUOTA_KEYCHAIN_TIMEOUT"] = "0.5"

    procs = [
        subprocess.Popen(
            [str(SHIM), "api", "user"],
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

    spawned = len(pids_file.read_text().split())
    assert spawned == 1, f"expected 1 security probe, got {spawned}"
    assert peak <= 1, f"expected peak waiting <= 1, got {peak}"
    assert not gh_calls.exists()


@pytest.mark.parametrize("sig_name", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_gh_shim_keychain_timeout_interrupt_cleans_up_security(
    tmp_path: Path, sig_name: str
) -> None:
    """F2 / F11: SIGINT/SIGTERM/SIGHUP during probe must kill the security child with zero orphans."""
    import signal

    sig = getattr(signal, sig_name)
    pidfile = tmp_path / "security.pid"
    env, _sec_calls, gh_calls = _setup_env(
        tmp_path, "Darwin", f"echo $$ > {pidfile}\nexec sleep 60"
    )
    env["GH_QUOTA_KEYCHAIN_TIMEOUT"] = "5"

    proc = subprocess.Popen(
        [str(SHIM), "api", "user"],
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
    sec_pid = int(pidfile.read_text().strip())

    os.killpg(proc.pid, sig)
    proc.communicate(timeout=5)
    assert not gh_calls.exists()

    reap_deadline = time.monotonic() + 2.0
    while time.monotonic() < reap_deadline and _pid_alive(sec_pid):
        time.sleep(0.05)
    assert not _pid_alive(sec_pid), f"security child {sec_pid} orphaned on {sig_name}"


def test_gh_shim_keychain_timeout_exit_36_records_lock_and_backs_off(tmp_path: Path) -> None:
    """F7 (g3): exit 36 (errSecInteractionNotAllowed) marks locked and writes backoff file."""
    env, sec_calls, gh_calls = _setup_env(tmp_path, "Darwin", "exit 36")
    lock = Path(env["GH_QUOTA_KEYCHAIN_LOCK_FILE"])

    first = subprocess.run(
        [str(SHIM), "api", "user"], env=env, capture_output=True, text=True, check=False
    )
    assert first.returncode == 1
    assert "interaction not allowed" in first.stderr.lower()
    assert lock.exists()
    assert not gh_calls.exists()

    second = subprocess.run(
        [str(SHIM), "api", "user"], env=env, capture_output=True, text=True, check=False
    )
    assert second.returncode == 1
    assert "ago" in second.stderr and f"rm {lock}" in second.stderr
    assert sec_calls.read_text().splitlines() == ["call"]


def test_gh_shim_keychain_timeout_exit_44_clears_lock(tmp_path: Path) -> None:
    """F7 (g5): exit 44 (item not found, keychain unlocked) clears lock file."""
    env, sec_calls, gh_calls = _setup_env(tmp_path, "Darwin", "exit 44")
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


@pytest.mark.parametrize("rc", [1, 51, 128])
def test_gh_shim_keychain_timeout_other_exit_codes_keep_lock(tmp_path: Path, rc: int) -> None:
    """F7 (g11): exit codes other than 0/44/36 pass through and do not unlink an existing lock."""
    env, sec_calls, gh_calls = _setup_env(tmp_path, "Darwin", f"exit {rc}")
    lock = Path(env["GH_QUOTA_KEYCHAIN_LOCK_FILE"])
    lock.parent.mkdir(parents=True)
    lock.write_text(f"{time.time() - 120:.3f}\n")

    done = subprocess.run(
        [str(SHIM), "api", "user"], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    assert sec_calls.read_text().splitlines() == ["call"]
    assert gh_calls.read_text().strip() == "api user"
    assert lock.exists()


@pytest.mark.parametrize(
    "args",
    [
        ["--version"],
        ["version"],
        ["--help"],
        ["-h"],
        ["help"],
        ["config", "list"],
        ["completion"],
        ["auth", "login"],
        ["auth", "--help"],
        ["pr", "--help"],
        ["pr", "-h"],
    ],
)
def test_gh_shim_keychain_timeout_skips_non_keychain_commands_in_backoff(
    tmp_path: Path, args: list[str]
) -> None:
    """F4 / F7 (g7): commands that need no keychain read bypass the guard even during backoff."""
    env, sec_calls, gh_calls = _setup_env(tmp_path, "Darwin", "exec sleep 60")
    lock = Path(env["GH_QUOTA_KEYCHAIN_LOCK_FILE"])
    lock.parent.mkdir(parents=True)
    lock.write_text(f"{time.time():.3f}\n")

    done = subprocess.run([str(SHIM), *args], env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    assert not sec_calls.exists()
    assert gh_calls.read_text().strip() == " ".join(args)


@pytest.mark.parametrize("content", ["", "garbage\n", "nan\n", "inf\n", "9999999999\n"])
def test_gh_shim_keychain_timeout_ignores_invalid_or_future_lock_timestamps(
    tmp_path: Path, content: str
) -> None:
    """F5: empty, garbage, non-finite, and future timestamps are ignored."""
    env, sec_calls, gh_calls = _setup_env(tmp_path, "Darwin", "exit 0")
    lock = Path(env["GH_QUOTA_KEYCHAIN_LOCK_FILE"])
    lock.parent.mkdir(parents=True)
    lock.write_text(content)

    done = subprocess.run(
        [str(SHIM), "api", "user"], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    assert sec_calls.read_text().splitlines() == ["call"]
    assert gh_calls.read_text().strip() == "api user"


def test_gh_shim_keychain_timeout_fails_open_on_bad_env_or_broken_python(tmp_path: Path) -> None:
    """F5: bad GH_QUOTA_KEYCHAIN_TIMEOUT or broken python3 stub must not block gh."""
    env, _sec_calls, gh_calls = _setup_env(tmp_path, "Darwin", "exit 0")
    env["GH_QUOTA_KEYCHAIN_TIMEOUT"] = "5s"
    done = subprocess.run(
        [str(SHIM), "api", "user"], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    assert gh_calls.read_text().strip() == "api user"

    stub_dir = tmp_path / "stub"
    stub_dir.mkdir()
    env2, _sec_calls2, gh_calls2 = _setup_env(stub_dir, "Darwin", "exit 0")
    bindir2 = Path(env2["PATH"].split(":")[0])
    _write_exe(bindir2 / "python3", "echo 'xcode-select: no developer tools' >&2\nexit 1")
    done2 = subprocess.run(
        [str(SHIM), "api", "user"], env=env2, capture_output=True, text=True, check=False
    )
    assert done2.returncode == 0, done2.stderr
    assert gh_calls2.read_text().strip() == "api user"


@pytest.mark.parametrize(
    "args",
    [
        ["auth", "token", "-h", "github.com"],
        ["auth", "status", "-h", "github.com"],
        ["repo", "edit", "-h", "https://example.com"],
        ["repo", "create", "foo", "--public", "-h", "https://example.com"],
    ],
)
def test_gh_shim_keychain_timeout_auth_hostname_flag_is_guarded(
    tmp_path: Path, args: list[str]
) -> None:
    """F9 / F15: -h with a following value means --hostname or --homepage, not --help."""
    env, sec_calls, gh_calls = _setup_env(tmp_path, "Darwin", "exit 36")

    done = subprocess.run([str(SHIM), *args], env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 1
    assert "locked" in done.stderr.lower()
    assert sec_calls.read_text().splitlines() == ["call"]
    assert not gh_calls.exists()


@pytest.mark.parametrize("sig_name", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_gh_shim_keychain_timeout_signal_to_guard_python_exits_and_skips_gh(
    tmp_path: Path, sig_name: str
) -> None:
    """F11 / F13 (s11): killing the guard's Python exits 128+sig, leaves no orphan, and never runs gh."""
    import signal

    sig = getattr(signal, sig_name)
    pidfile = tmp_path / "security.pid"
    env, _sec_calls, gh_calls = _setup_env(
        tmp_path, "Darwin", f"echo $$ > {pidfile}\nexec sleep 60"
    )
    env["GH_QUOTA_KEYCHAIN_TIMEOUT"] = "5"

    proc = subprocess.Popen(
        [str(SHIM), "api", "user"],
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
    sec_pid = int(pidfile.read_text().strip())
    py_pid = int(
        subprocess.check_output(["ps", "-o", "ppid=", "-p", str(sec_pid)], text=True).strip()
    )

    os.kill(py_pid, sig)
    out, _err = proc.communicate(timeout=5)
    assert proc.returncode == 128 + int(sig), f"expected {128 + int(sig)}, got {proc.returncode}"
    assert "ok" not in out
    assert not gh_calls.exists()

    reap_deadline = time.monotonic() + 2.0
    while time.monotonic() < reap_deadline and _pid_alive(sec_pid):
        time.sleep(0.05)
    assert not _pid_alive(sec_pid), f"security child {sec_pid} orphaned on {sig_name}"


def test_gh_shim_keychain_timeout_flock_wait_is_bounded(tmp_path: Path) -> None:
    """F12: a held probe flock (e.g. suspended holder) times out cleanly instead of blocking forever."""
    import fcntl

    env, sec_calls, gh_calls = _setup_env(tmp_path, "Darwin", "exit 0")
    env["GH_QUOTA_KEYCHAIN_TIMEOUT"] = "0.2"
    probe_lock = Path(f"{env['GH_QUOTA_KEYCHAIN_LOCK_FILE']}.probe.lock")
    probe_lock.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(probe_lock, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        start = time.monotonic()
        done = subprocess.run(
            [str(SHIM), "api", "user"], env=env, capture_output=True, text=True, check=False
        )
        elapsed = time.monotonic() - start
        assert elapsed < 3.0, f"flock wait took {elapsed:.2f}s"
        assert done.returncode == 1
        assert "locked" in done.stderr.lower() and "another keychain probe" in done.stderr.lower()
        assert not sec_calls.exists()
        assert not gh_calls.exists()
    finally:
        os.close(fd)


def test_gh_shim_keychain_timeout_honours_small_clock_jitter(tmp_path: Path) -> None:
    """F18 (s23/e23): a timestamp 0.5s ahead is within the 1s jitter allowance and still backs off."""
    env, sec_calls, gh_calls = _setup_env(tmp_path, "Darwin", "exit 0")
    lock = Path(env["GH_QUOTA_KEYCHAIN_LOCK_FILE"])
    lock.parent.mkdir(parents=True)
    lock.write_text(f"{time.time() + 0.5!r}\n")

    done = subprocess.run(
        [str(SHIM), "api", "user"], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 1
    assert "locked" in done.stderr.lower()
    assert not sec_calls.exists()
    assert not gh_calls.exists()


def test_gh_shim_keychain_timeout_preserves_nohup_sighup(tmp_path: Path) -> None:
    """F17: under nohup (SIGHUP=SIG_IGN), SIGHUP mid-probe must not abort gh with 129."""
    import signal

    pidfile = tmp_path / "security.pid"
    env, _sec_calls, gh_calls = _setup_env(
        tmp_path, "Darwin", f"echo $$ > {pidfile}\nsleep 0.3\nexit 0"
    )
    env["GH_QUOTA_KEYCHAIN_TIMEOUT"] = "2"

    proc = subprocess.Popen(
        ["nohup", str(SHIM), "api", "user"],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and not pidfile.exists():
        time.sleep(0.02)
    assert pidfile.exists(), "security stub never started"
    os.killpg(proc.pid, signal.SIGHUP)
    out, _ = proc.communicate(timeout=5)
    assert proc.returncode == 0, f"expected 0 under nohup, got {proc.returncode}: {out}"
    assert gh_calls.read_text().strip() == "api user"


def test_gh_shim_keychain_timeout_queued_unlocked_probes_make_progress(tmp_path: Path) -> None:
    """F16: unlocked probes taking longer in total than timeout+1s do not fail as locked while making progress."""
    env, _sec_calls, gh_calls = _setup_env(tmp_path, "Darwin", "sleep 0.2\nexit 0")
    env["GH_QUOTA_KEYCHAIN_TIMEOUT"] = "0.5"

    # 10 * 0.2s = 2.0s > timeout + 1.0s (1.5s)
    procs = [
        subprocess.Popen(
            [str(SHIM), "api", "user"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(10)
    ]
    for p in procs:
        _, err = p.communicate(timeout=15)
        assert p.returncode == 0, f"unlocked busy keychain falsely refused: {err}"
    assert len(gh_calls.read_text().splitlines()) == 10
