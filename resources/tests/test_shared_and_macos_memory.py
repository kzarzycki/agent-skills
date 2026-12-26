"""queue.lock_dir, cross-account lock liveness, macOS memory-pressure admission and the agent-limits watchdog (#4856).
Every macOS probe is injected, so each branch runs on Linux."""

from __future__ import annotations

import errno
import importlib.util
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "agent-limits" / "scripts"
sys.path.insert(0, str(SCRIPTS))


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"{name}_4856", SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


agent_limits = load("agent_limits")
heavy = agent_limits.heavy  # the module agent-limits imported, so classes and patches are shared
oom_rerun = load("oom_rerun")

VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               1000.
Pages occupied by compressor:             64000.
"""


@pytest.fixture(autouse=True)
def reset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(heavy, "lock_dir", None)


def config(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "resources.yml"
    path.write_text(text)
    return path


# --- queue.lock_dir ---------------------------------------------------------------------------


def test_lock_dir_is_read_with_tilde_expanded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    found = heavy.queue_config(config(tmp_path, "queue:\n  slots: 1\n  lock_dir: ~/shared\n"))
    assert found == {"slots": 1, "lock_dir": str(tmp_path / "shared")}


@pytest.mark.parametrize("value", ["''", "relative/dir", "5", "true"])
def test_lock_dir_off_its_form_is_refused(tmp_path: Path, value: str) -> None:
    with pytest.raises(heavy.ConfigError, match="queue.lock_dir"):
        heavy.queue_config(config(tmp_path, f"queue:\n  lock_dir: {value}\n"))


def test_lock_dir_unset_keeps_the_default_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert heavy.folder() == tmp_path / "gatekeeper"


def test_lock_dir_is_made_shared_safe_and_files_are_world_writable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(heavy, "probe", lambda command: None)
    os.umask(0o077)
    shared = tmp_path / "a" / "queue"
    fds = heavy.admit({"slots": 1, "lock_dir": str(shared)}, {})
    assert stat.S_IMODE(shared.stat().st_mode) == 0o1777
    slot = shared / "gate.1.lock"
    assert stat.S_IMODE(slot.stat().st_mode) == 0o666
    assert heavy.held_by_other(slot) == str(os.getpid())
    for fd in fds:
        os.close(fd)


def test_plan_names_the_lock_dir() -> None:
    assert "lock_dir /x" in heavy.plan({"slots": 1, "lock_dir": "/x"})


# --- EPERM ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "alive"),
    [(None, True), (ProcessLookupError(), False), (PermissionError(errno.EPERM, "no"), True)],
)
def test_pid_alive_reads_eperm_as_another_accounts_process(
    monkeypatch: pytest.MonkeyPatch, error: Exception | None, alive: bool
) -> None:
    def kill(pid: int, sig: int) -> None:
        if error:
            raise error

    monkeypatch.setattr(heavy.os, "kill", kill)
    assert heavy.pid_alive(4242) is alive


def test_a_marker_whose_pid_answers_eperm_is_never_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "heavy.7.lock"
    marker.write_text("7\n")

    def kill(pid: int, sig: int) -> None:
        raise PermissionError(errno.EPERM, "not yours")

    monkeypatch.setattr(heavy.os, "kill", kill)
    heavy.remove_stale(marker)
    assert marker.exists()
    monkeypatch.setattr(
        heavy.os, "kill", lambda pid, sig: (_ for _ in ()).throw(ProcessLookupError())
    )
    heavy.remove_stale(marker)
    assert not marker.exists()


# --- macOS pressure and compressor ------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("1\n", 1),
        ("2\n", 2),
        ("4\n", 4),
        ("3\n", None),
        ("The system is under WARN memory pressure", 2),
        ("memory pressure: critical", 4),
        ("normal", 1),
        ("", None),
    ],
)
def test_parse_pressure(text: str, level: int | None) -> None:
    assert heavy.parse_pressure(text) == level


def test_pressure_level_falls_back_to_memory_pressure(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = {("memory_pressure", "-Q"): "warn"}
    monkeypatch.setattr(heavy, "probe", lambda command: answers.get(tuple(command)))
    assert heavy.pressure_level() == 2
    monkeypatch.setattr(heavy, "probe", lambda command: None)
    assert heavy.pressure_level() is None


def test_compressor_mb() -> None:
    assert heavy.compressor_mb(VM_STAT) == 64000 * 16384 // (1 << 20)
    assert heavy.compressor_mb("nothing") is None


@pytest.mark.parametrize(("level", "waits"), [("1", False), ("2", True), ("4", True)])
def test_pressure_wait_reason(monkeypatch: pytest.MonkeyPatch, level: str, waits: bool) -> None:
    answers = {
        ("sysctl", "-n", "kern.memorystatus_vm_pressure_level"): level,
        ("vm_stat",): VM_STAT,
    }
    monkeypatch.setattr(heavy, "probe", lambda command: answers.get(tuple(command)))
    reason = heavy.pressure_wait_reason()
    if waits:
        assert reason and "pressure" in reason and "compressor 1000 MiB" in reason
        assert {"2": "warn", "4": "critical"}[level] in reason
    else:
        assert reason is None


def test_admission_waits_for_pressure_to_return_to_normal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(heavy, "lock_dir", tmp_path)
    monkeypatch.setattr(heavy, "POLL_SECONDS", 0.01)
    levels = iter([4, 4, 2, 1])
    monkeypatch.setattr(heavy, "pressure_level", lambda: next(levels))
    monkeypatch.setattr(heavy, "compressor_mb", lambda text=None: 7)
    other = os.open(tmp_path / "gate.2.lock", os.O_WRONLY | os.O_CREAT)  # a run ahead of this one
    import fcntl

    fcntl.flock(other, fcntl.LOCK_EX)
    os.write(other, b"1\n")
    mine = tmp_path / "gate.1.lock"
    mine.touch()
    heavy.wait_for_memory({}, mine, heavy.Sayer())
    os.close(other)
    err = capsys.readouterr().err
    assert "waiting for memory: macOS memory pressure critical (level 4), compressor 7 MiB" in err


def test_admission_without_another_run_never_waits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(heavy, "lock_dir", tmp_path)
    monkeypatch.setattr(heavy, "pressure_level", lambda: 4)
    started = time.monotonic()
    heavy.wait_for_memory({}, tmp_path / "gate.1.lock", heavy.Sayer())
    assert time.monotonic() - started < 1


# --- agent-limits watchdog --------------------------------------------------------------------


def dog(**over):
    said: list[str] = []
    base = {
        "interval": 0.01,
        "grace": 0.5,
        "pressure": lambda: 1,
        "swap": lambda: 0,
        "rss": lambda pgid: 0.0,
        "say": said.append,
    }
    return agent_limits.Watchdog(**{**base, **over}), said


def run_watch(tmp_path: Path, watchdog, script: str = "import time; time.sleep(30)"):
    marker = tmp_path / "marker"
    env = {**os.environ, "OOM_RERUN_MARKER": str(marker)}
    code = agent_limits.watch([sys.executable, "-c", script], env, watchdog)
    return code, marker


def test_a_clean_run_keeps_its_exit_code(tmp_path: Path) -> None:
    watchdog, _ = dog()
    code, marker = run_watch(tmp_path, watchdog, "raise SystemExit(5)")
    assert code == 5
    assert not marker.exists()


def test_warn_says_once_and_kills_nothing(tmp_path: Path) -> None:
    watchdog, said = dog(pressure=lambda: 2)
    code, _ = run_watch(tmp_path, watchdog, "import time; time.sleep(0.3)")
    assert code == 0
    assert said == ["agent-limits: macOS memory pressure is warn; not killing yet"]


@pytest.mark.parametrize(
    ("over", "reason"),
    [
        ({"pressure": lambda: 4}, "memory-pressure-critical"),
        ({"max_swap_used_mb": 10, "swap": lambda: 11}, "swap"),
        ({"memory_max_mb": 100, "rss": lambda pgid: 101.0}, "rss"),
    ],
)
def test_a_limit_kills_the_group_and_leaves_an_oom_rerun_marker(
    tmp_path: Path, over: dict, reason: str
) -> None:
    watchdog, said = dog(**over)
    code, marker = run_watch(tmp_path, watchdog)
    assert code == agent_limits.WATCHDOG_EXIT == oom_rerun.WATCHDOG_EXIT
    assert f'"reason": "{reason}"' in marker.read_text()
    assert any(line.startswith("agent-limits: oom-kill {") for line in said)


def test_a_child_that_ignores_sigterm_is_killed_after_the_grace(tmp_path: Path) -> None:
    watchdog, _ = dog(pressure=lambda: 4, grace=0.3)
    script = "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)"
    started = time.monotonic()
    code, _ = run_watch(tmp_path, watchdog, script)
    assert code == agent_limits.WATCHDOG_EXIT
    assert time.monotonic() - started < 10


def test_the_group_includes_grandchildren(tmp_path: Path) -> None:
    pidfile = tmp_path / "pid"
    watchdog, _ = dog(
        pressure=lambda: 4 if pidfile.exists() and pidfile.read_text() else 1, grace=0.2
    )
    script = (
        "import subprocess,sys,time;"
        f"p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)']);open({str(pidfile)!r},'w').write(str(p.pid));"
        "time.sleep(30)"
    )
    run_watch(tmp_path, watchdog, script)
    pid = int(pidfile.read_text())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
            state = subprocess.run(
                ["ps", "-o", "stat=", "-p", str(pid)],
                capture_output=True,
                text=True,
                check=False,
            ).stdout.strip()
            if not state or state.startswith("Z") or "zombie" in state:
                break
            time.sleep(0.05)
        except ProcessLookupError:
            break
    else:
        pytest.fail("grandchild survived the group kill")


def test_group_rss_sums_one_group(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(heavy, "probe", lambda command: " 10 2048\n 10 1024\n 11 4096\nbad\n")
    assert agent_limits.group_rss_mb(10) == 3.0


def test_watchdog_settings_from_env_and_queue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents" / "resources.yml").write_text(
        "queue:\n  memory:\n    max_swap_used_mb: 500\n"
    )
    monkeypatch.setenv("HOME", str(tmp_path))
    settings = agent_limits.watchdog_settings(
        {"AGENT_LIMITS_WATCHDOG_INTERVAL": "0.5", "AGENT_LIMITS_MEMORY_MAX_MB": "900"}
    )
    assert (settings.interval, settings.max_swap_used_mb, settings.memory_max_mb) == (0.5, 500, 900)
    assert (
        agent_limits.watchdog_settings({"AGENT_LIMITS_MAX_SWAP_USED_MB": "7"}).max_swap_used_mb == 7
    )
    assert agent_limits.watchdog_settings({"AGENT_LIMITS_KILL_GRACE": "0"}).grace == 0
    with pytest.raises(heavy.ConfigError, match="must be a number"):
        agent_limits.watchdog_settings({"AGENT_LIMITS_KILL_GRACE": "soon"})


def test_main_on_macos_runs_taskpolicy_under_the_watchdog(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list = []
    monkeypatch.setattr(agent_limits.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(agent_limits.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(agent_limits, "run_prefix", lambda env: None)
    monkeypatch.setattr(agent_limits, "watch", lambda line, env, d: seen.append(line) or 9)
    assert agent_limits.main(["--", "agent", "x"]) == 9
    assert seen == [["taskpolicy", "-b", "agent", "x"]]


# --- oom-rerun --------------------------------------------------------------------------------


def test_oom_rerun_reruns_once_after_a_watchdog_kill(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    count = tmp_path / "count"
    script = (
        "import os,sys;p=sys.argv[1];n=int(open(p).read()) if os.path.exists(p) else 0;open(p,'w').write(str(n+1));"
        "m=os.environ['OOM_RERUN_MARKER'];\n"
        "if n==0: open(m,'w').write('{}'); raise SystemExit(86)"
    )
    code = oom_rerun.run([sys.executable, "-c", script, str(count)], env={}, uid=0)
    assert code == 0
    assert count.read_text() == "2"
    assert "agent-limits' memory watchdog" in capsys.readouterr().err


def test_oom_rerun_ignores_exit_86_without_a_marker(tmp_path: Path) -> None:
    count = tmp_path / "count"
    script = "import sys;open(sys.argv[1],'a').write('x');raise SystemExit(86)"
    assert oom_rerun.run([sys.executable, "-c", script, str(count)], env={}, uid=0) == 86
    assert count.read_text() == "x"
