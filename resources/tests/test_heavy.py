"""heavy: the optional host queue (slots, the memory check inside a capping cgroup), the prefix agent-limits
exports for it, and the machine keys it replaced (#4757)."""

from __future__ import annotations

import contextlib
import fcntl
import importlib.util
import os
import signal
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "agent-limits" / "scripts"
HEAVY = SCRIPTS / "heavy.py"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


heavy = load("heavy")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home of its own with an empty ~/.agents, a cache of its own and no cgroup, meminfo or memory pressure of the
    host's: macOS's `sysctl` reads as normal pressure, so a loaded Mac doesn't change what a run waits for."""
    probes = tmp_path / "probes"
    probes.mkdir()
    (probes / "sysctl").write_text("#!/bin/sh\necho 1\n")
    (probes / "sysctl").chmod(0o755)
    monkeypatch.setenv("PATH", f"{probes}{os.pathsep}{os.environ['PATH']}")
    (tmp_path / ".agents").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("RESOURCES_SELF_CGROUP", str(tmp_path / "no-cgroup"))
    monkeypatch.setenv("RESOURCES_MEMINFO", str(tmp_path / "meminfo"))
    for name in (
        "LOOP_HEAVY_ADMITTED",
        "LOOP_GATE_SLOT_HELD",
        "LOOP_HEAVY_LOCK",
        "GATE_JOBS",
        "GATEKEEPER_RUN_PREFIX",
    ):
        monkeypatch.delenv(name, raising=False)
    meminfo(tmp_path, available_mb=64000)
    return tmp_path


def meminfo(home: Path, available_mb: int, swap_used_mb: int = 0) -> None:
    (home / "meminfo").write_text(
        f"MemTotal: 67108864 kB\nMemAvailable: {available_mb * 1024} kB\n"
        f"SwapTotal: 4194304 kB\nSwapFree: {4194304 - swap_used_mb * 1024} kB\n"
    )


def configure(home: Path, text: str) -> None:
    (home / ".agents" / "resources.yml").write_text(text)


def run(*args: str, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(HEAVY), *args], capture_output=True, text=True, check=False, **kw
    )


def start(home: Path, name: str, *options: str) -> subprocess.Popen:
    """A heavy run that writes `<name>.started` with its queue variables, then holds until `<name>.go` exists."""
    body = (
        f'env | grep -E "^(LOOP_GATE_SLOT_HELD|GATE_JOBS|LOOP_HEAVY_ADMITTED)=" > {home}/{name}.started;'
        # bounded, so a run left behind by a failed test ends by itself (about 30 s)
        f" i=0; while [ ! -f {home}/{name}.go ] && [ $i -lt 600 ]; do sleep 0.05; i=$((i+1)); done"
    )
    proc = subprocess.Popen(
        [sys.executable, str(HEAVY), *options, "sh", "-c", body],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    STARTED.append(proc)
    return proc


STARTED: list[subprocess.Popen] = []


@pytest.fixture(autouse=True)
def stop_started() -> Iterator[None]:
    """Every run a test started is stopped with its group when the test ends, passed or not."""
    yield
    while STARTED:
        proc = STARTED.pop()
        if proc.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()


def wait_for(path: Path, seconds: float = 10.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if path.exists():
            return True
        time.sleep(0.05)
    return False


def finish(home: Path, name: str, proc: subprocess.Popen) -> tuple[int, str]:
    (home / f"{name}.go").touch()
    _, err = proc.communicate(timeout=20)
    return proc.returncode, err


def test_queue_off_runs_at_once_and_plan_says_so(home: Path) -> None:
    done = run("sh", "-c", "exit 7")
    assert done.returncode == 7
    assert "queue off" in run("--plan").stdout
    assert not (home / "cache" / "gatekeeper").exists()


def test_queue_slots_one_second_run_waits_for_the_first(home: Path) -> None:
    configure(home, "queue:\n  slots: 1\n")
    first = start(home, "a")
    assert wait_for(home / "a.started")
    second = start(home, "b")
    try:
        time.sleep(1.0)
        assert not (home / "b.started").exists(), (
            "the second run started while the only slot was held"
        )
    finally:
        code, _ = finish(home, "a", first)
    assert code == 0
    assert wait_for(home / "b.started")
    code, err = finish(home, "b", second)
    assert code == 0
    assert "heavy: waiting for a host slot (queue.slots 1, all held)" in err
    said = (home / "b.started").read_text()
    assert f"LOOP_GATE_SLOT_HELD={home}/cache/gatekeeper/gate.1.lock" in said


def test_landing_metrics_heavy_reports_how_long_a_queued_run_waited(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(home, "queue:\n  slots: 1\n")
    first = start(home, "a")
    assert wait_for(home / "a.started")
    monkeypatch.setenv("GATEKEEPER_WAIT_FILE", str(home / "waited"))
    second = start(home, "b")
    try:
        time.sleep(2.0)
    finally:
        finish(home, "a", first)
    assert wait_for(home / "b.started")
    finish(home, "b", second)
    assert int((home / "waited").read_text()) >= 1


def test_queue_slots_two_runs_share_two_slots_and_split_the_cores(home: Path) -> None:
    configure(home, "queue:\n  slots: 2\n")
    first, second = start(home, "a"), start(home, "b")
    assert wait_for(home / "a.started") and wait_for(home / "b.started")
    finish(home, "a", first)
    finish(home, "b", second)
    held = {
        line
        for name in "ab"
        for line in (home / f"{name}.started").read_text().split()
        if "SLOT_HELD" in line
    }
    assert {h.rsplit("/", 1)[1] for h in held} == {"gate.1.lock", "gate.2.lock"}
    assert f"GATE_JOBS={max(1, (os.cpu_count() or 1) // 2)}" in (home / "a.started").read_text()


def test_queue_slots_keep_a_gate_jobs_the_caller_set(home: Path) -> None:
    configure(home, "queue:\n  slots: 4\n")
    done = run("sh", "-c", 'echo "$GATE_JOBS"', env={**os.environ, "GATE_JOBS": "3"})
    assert done.stdout.strip() == "3"


def test_queue_memory_only_waits_for_free_memory_and_takes_no_slot(home: Path) -> None:
    configure(home, "queue:\n  memory:\n    min_available_mb: 1000\n")
    meminfo(home, available_mb=500)
    first = start(home, "a")
    assert wait_for(home / "a.started"), "a run with nothing else running must start at once"
    second = start(home, "b")
    try:
        time.sleep(1.0)
        assert not (home / "b.started").exists(), "the second run started under the memory floor"
        meminfo(home, available_mb=2000)
        assert wait_for(home / "b.started")
    finally:
        finish(home, "a", first)
    code, err = finish(home, "b", second)
    assert code == 0
    assert "heavy: waiting for memory: free memory 500 MiB < 1000 MiB" in err
    assert "LOOP_GATE_SLOT_HELD" not in (home / "b.started").read_text()
    assert not list((home / "cache" / "gatekeeper").glob("gate.*.lock"))


def test_queue_memory_waits_on_swap_while_another_run_runs(home: Path) -> None:
    configure(home, "queue:\n  slots: 2\n  memory:\n    max_swap_used_mb: 100\n")
    meminfo(home, available_mb=64000, swap_used_mb=500)
    first = start(home, "a")
    assert wait_for(home / "a.started")
    second = start(home, "b")
    try:
        time.sleep(1.0)
        assert not (home / "b.started").exists()
    finally:
        finish(home, "a", first)
    assert wait_for(home / "b.started"), "the wait ends once the run ahead finishes"
    _, err = finish(home, "b", second)
    assert "waiting for memory: swap used 500 MiB > 100 MiB" in err


@pytest.mark.parametrize(
    "memory",
    ["", "  memory:\n    min_available_mb: 100\n", "  memory:\n    min_available_mb: 8000\n"],
)
def test_heavy_needs_mb_replaces_the_floor_while_another_run_holds_the_queue(
    home: Path, memory: str
) -> None:
    configure(home, f"queue:\n  slots: 3\n{memory}")
    meminfo(home, available_mb=1000)
    first = start(home, "a")
    assert wait_for(home / "a.started")
    small = start(home, "small", "--needs-mb", "300")
    assert wait_for(home / "small.started"), "300 MB fits in 1,000 MB free"
    assert finish(home, "small", small)[0] == 0
    big = start(home, "big", "--needs-mb", "6000", "--")
    try:
        time.sleep(1.0)
        assert not (home / "big.started").exists(), "6,000 MB does not fit in 1,000 MB free"
    finally:
        finish(home, "a", first)
    assert wait_for(home / "big.started"), "the wait ends once the run ahead finishes"
    code, err = finish(home, "big", big)
    assert code == 0
    assert "heavy: waiting for memory: free memory 1000 MiB < 6000 MiB (--needs-mb)" in err


def test_heavy_needs_mb_plan_names_the_need(home: Path) -> None:
    configure(home, "queue:\n  memory:\n    min_available_mb: 4096\n    max_swap_used_mb: 100\n")
    said = run("--needs-mb", "6000", "--plan").stdout
    assert "min_available_mb 6000 (--needs-mb)" in said and "max_swap_used_mb 100" in said
    assert "4096" not in said
    assert run("--plan", "--needs-mb", "6000").stdout == said


def test_heavy_needs_mb_leaves_a_queue_that_is_off_off(home: Path) -> None:
    meminfo(home, available_mb=1)
    done = run("--needs-mb", "6000", "--", "sh", "-c", "exit 7")
    assert done.returncode == 7 and done.stderr == ""
    assert not (home / "cache" / "gatekeeper").exists()
    said = run("--needs-mb", "6000", "--plan").stdout
    assert "queue off" in said and "--needs-mb 6000" in said


def test_heavy_needs_mb_after_the_command_is_the_commands(home: Path) -> None:
    done = run("echo", "--needs-mb", "5")
    assert done.stdout.strip() == "--needs-mb 5"


@pytest.mark.parametrize(
    "args", [["--needs-mb"], ["--needs-mb", "0", "true"], ["--needs-mb", "lots", "true"]]
)
def test_heavy_needs_mb_off_its_form_is_refused(home: Path, args: list[str]) -> None:
    done = run(*args)
    assert done.returncode == 2
    assert "--needs-mb" in done.stderr and len(done.stderr.strip().splitlines()) == 1


def cgroup_tree(home: Path, slice_max: str, slice_current: int, scope_max: str = "max") -> None:
    root = home / "cgroup"
    scope = root / "agents.slice" / "claude-1.scope"
    scope.mkdir(parents=True)
    (root / "agents.slice" / "memory.max").write_text(f"{slice_max}\n")
    (root / "agents.slice" / "memory.current").write_text(f"{slice_current}\n")
    (scope / "memory.max").write_text(f"{scope_max}\n")
    (scope / "memory.current").write_text("1048576\n")
    (home / "self-cgroup").write_text("0::/agents.slice/claude-1.scope\n")


def test_queue_memory_reads_the_slice_room_not_the_scope_or_the_host(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gib = 1 << 30
    cgroup_tree(home, slice_max=str(8 * gib), slice_current=8 * gib - 512 * (1 << 20))
    monkeypatch.setenv("RESOURCES_CGROUP_ROOT", str(home / "cgroup"))
    monkeypatch.setenv("RESOURCES_SELF_CGROUP", str(home / "self-cgroup"))
    assert heavy.capping_cgroup() == home / "cgroup" / "agents.slice"
    assert heavy.available_mb() == 512
    assert heavy.memory_wait_reason({"min_available_mb": 1000}) == "free memory 512 MiB < 1000 MiB"


def test_queue_memory_reads_the_host_where_no_cgroup_caps(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cgroup_tree(home, slice_max="max", slice_current=1)
    monkeypatch.setenv("RESOURCES_CGROUP_ROOT", str(home / "cgroup"))
    monkeypatch.setenv("RESOURCES_SELF_CGROUP", str(home / "self-cgroup"))
    meminfo(home, available_mb=3000)
    assert heavy.capping_cgroup() is None
    assert heavy.available_mb() == 3000


def test_queue_nested_run_under_an_admitted_one_starts_at_once(home: Path) -> None:
    configure(home, "queue:\n  slots: 1\n")
    inner = f"{sys.executable} {HEAVY} sh -c 'echo nested'"
    done = run("sh", "-c", inner, timeout=20)
    assert done.returncode == 0 and done.stdout.strip() == "nested"


def test_queue_lead_lock_is_held_and_not_passed_on(home: Path) -> None:
    lock = home / "locks" / "lead.lock"
    done = run(
        "sh", "-c", 'echo "[$LOOP_HEAVY_LOCK]"', env={**os.environ, "LOOP_HEAVY_LOCK": str(lock)}
    )
    assert done.stdout.strip() == "[]"
    assert lock.exists()


def waited_behind(
    monkeypatch: pytest.MonkeyPatch, held: Path, take: Callable[[], int | None]
) -> list[str]:
    """Run `take` while `held` is locked, release it once three waiting lines are said (an event, not a fixed hold,
    so a loaded host is only slower, #4814), and give the lines said."""
    said: list[str] = []
    thrice = threading.Event()

    def say(text: str) -> None:
        said.append(text)
        if len(said) >= 3:
            thrice.set()

    monkeypatch.setattr(heavy, "say", say)
    monkeypatch.setattr(heavy, "SAY_SECONDS", 0.1)
    monkeypatch.setattr(heavy, "POLL_SECONDS", 0.02)
    held.parent.mkdir(parents=True, exist_ok=True)
    holder = os.open(held, os.O_WRONLY | os.O_CREAT)
    fcntl.flock(holder, fcntl.LOCK_EX)
    got: list[int | None] = []
    waiter = threading.Thread(target=lambda: got.append(take()), daemon=True)
    waiter.start()
    try:
        assert thrice.wait(30), said
        assert not got, "the run was admitted while the lock was held"
    finally:
        os.close(holder)
    waiter.join(30)
    assert got and got[0] is not None
    os.close(got[0])
    return said


def test_queue_slot_wait_repeats_its_waiting_line(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    heavy.make_folder()
    said = waited_behind(
        monkeypatch, heavy.slot_path(1), lambda: heavy.take_slot(1, heavy.Sayer())[0]
    )
    assert set(said) == {"waiting for a host slot (queue.slots 1, all held)"}


def test_queue_lead_lock_wait_repeats_its_waiting_line(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = home / "locks" / "lead.lock"
    env = {"LOOP_HEAVY_LOCK": str(lock)}
    said = waited_behind(monkeypatch, lock, lambda: heavy.take_lead_lock(env))
    assert set(said) == {f"waiting for the lead's heavy lock {lock}"}
    assert env == {}
    with lock.open("a") as again:  # released once the run's fd closes
        fcntl.flock(again, fcntl.LOCK_EX | fcntl.LOCK_NB)


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("queue:\n  slots: 0\n", "`queue.slots` must be a whole number from 1"),
        ("queue:\n  slots: two\n", "`queue.slots` must be a whole number from 1"),
        ("queue:\n  memory:\n    min_available_mb: 0\n", "must be a positive number"),
        ("queue:\n  memory:\n    free: 1\n", "unknown key `free`"),
        ("queue:\n  burst: 1\n", "unknown key `burst`"),
        ("queue: {slots: 2}\n", "`queue` must be a map"),
        ("limits: on\n", "unknown key `limits`"),
    ],
)
def test_queue_config_off_its_form_is_refused_naming_the_key(
    home: Path, text: str, said: str
) -> None:
    configure(home, text)
    done = run("true")
    assert done.returncode == 2
    assert said in done.stderr and len(done.stderr.strip().splitlines()) == 1


@pytest.mark.parametrize(
    ("key", "home_said"),
    [
        ("heavy_wrapper", "GATEKEEPER_RUN_PREFIX"),
        ("min_available_mb", "`queue.memory.min_available_mb`"),
        ("max_swap_used_mb", "`queue.memory.max_swap_used_mb`"),
        ("load_wait_seconds", "remove it"),
    ],
)
def test_old_key_in_loop_local_is_refused_naming_its_new_home(
    home: Path, key: str, home_said: str
) -> None:
    (home / ".agents" / "loop.local.yml").write_text(
        f"host:\n  name: box\n  capabilities:\n    - os:linux\n  {key}: 1\n"
    )
    done = run("true")
    assert done.returncode == 2
    line = done.stderr.strip()
    assert len(line.splitlines()) == 1
    assert f"`host.{key}` is gone (#4757)" in line and home_said in line and "MIGRATING.md" in line


def test_old_key_absent_leaves_other_host_keys_alone(home: Path) -> None:
    (home / ".agents" / "loop.local.yml").write_text("host:\n  name: box\n  max_load: 8\n")
    assert run("true").returncode == 0


# --- the prefix agent-limits exports ----------------------------------------------------------


def fake_bin(home: Path) -> Path:
    """A PATH with a systemd-run that records the prefix its command would get, and a systemctl that works."""
    bin_dir = home / "bin"
    bin_dir.mkdir()
    for name, body in (
        ("systemd-run", f'printf "[%s]" "$GATEKEEPER_RUN_PREFIX" > {home}/prefix'),
        ("systemctl", "exit 0"),
    ):
        path = bin_dir / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return bin_dir


def launch(home: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    base = {k: v for k, v in os.environ.items() if k != "GATEKEEPER_RUN_PREFIX"}
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "agent_limits.py"), *args],
        env={
            **base,
            "PATH": f"{fake_bin(home)}:/usr/bin:/bin:/usr/sbin",
            **env,
        },  # sbin: macOS's taskpolicy
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.skipif(sys.platform != "linux", reason="the systemd backend")
def test_prefix_is_exported_when_queue_is_set(home: Path) -> None:
    configure(home, "queue:\n  slots: 2\n")
    assert launch(home, "claude").returncode == 0
    prefix = (home / "prefix").read_text()[1:-1]
    assert prefix.split() == [sys.executable, str(HEAVY)]


@pytest.mark.skipif(sys.platform != "linux", reason="the systemd backend")
def test_prefix_is_exported_for_a_memory_only_queue(home: Path) -> None:
    configure(home, "queue:\n  memory:\n    max_swap_used_mb: 512\n")
    assert launch(home, "claude").returncode == 0
    assert (home / "prefix").read_text().endswith("heavy.py]")


@pytest.mark.skipif(sys.platform != "linux", reason="the systemd backend")
@pytest.mark.parametrize("text", [None, "", "queue:\n"])
def test_prefix_is_not_exported_without_queue(home: Path, text: str | None) -> None:
    if text is not None:
        configure(home, text)
    assert launch(home, "claude").returncode == 0
    assert (home / "prefix").read_text() == "[]"


@pytest.mark.skipif(sys.platform != "linux", reason="the systemd backend")
def test_prefix_the_caller_set_is_kept(home: Path) -> None:
    configure(home, "queue:\n  slots: 2\n")
    assert launch(home, "claude", GATEKEEPER_RUN_PREFIX="nice -n 10").returncode == 0
    assert (home / "prefix").read_text() == "[nice -n 10]"


def test_prefix_config_off_its_form_stops_the_launch(home: Path) -> None:
    configure(home, "queue:\n  slots: -1\n")
    done = launch(home, "claude")
    assert done.returncode == 2
    assert "agent-limits:" in done.stderr and "`queue.slots`" in done.stderr
    assert not (home / "prefix").exists()


@pytest.mark.skipif(sys.platform != "linux", reason="the systemd backend")
def test_prefix_is_shown(home: Path) -> None:
    configure(home, "queue:\n  slots: 2\n")
    (home / "meminfo").write_text("MemTotal: 16777216 kB\nSwapTotal: 1 kB\n")
    shown = launch(home, "--show", RESOURCES_MEMINFO=str(home / "meminfo"))
    assert f"GATEKEEPER_RUN_PREFIX={sys.executable} {HEAVY}" in shown.stdout


def holder(path: Path, said: str) -> subprocess.Popen:
    """Another process holding `path`'s exclusive lock, its file saying `said`, until it is killed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    code = (
        "import fcntl, os, sys, time\n"
        f"fd = os.open({str(path)!r}, os.O_WRONLY | os.O_CREAT)\n"
        "fcntl.flock(fd, fcntl.LOCK_EX)\n"
        f"os.ftruncate(fd, 0); os.write(fd, {said!r}.encode())\n"
        "print('held', flush=True)\n"
        "time.sleep(60)\n"
    )
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    assert proc.stdout is not None and proc.stdout.readline().strip() == "held"
    return proc


@pytest.mark.parametrize(
    ("held", "said", "mine", "running"),
    [
        ("gate.1.lock", "123", "gate.2.lock", True),  # a run that runs
        ("gate.1.lock", "waiting", "gate.2.lock", True),  # a waiter ahead of this one
        (
            "gate.2.lock",
            "waiting",
            "gate.1.lock",
            False,
        ),  # a waiter behind this one: never both held back
        ("heavy.1.lock", "waiting", "heavy.2.lock", True),  # a memory-only waiter ahead, by pid
        ("heavy.2.lock", "123", "heavy.9.lock", True),
        ("other.lock", "123", "gate.1.lock", False),  # not a queue lock
    ],
)
def test_queue_memory_two_waiters_admit_the_first_and_hold_the_second(
    home: Path, held: str, said: str, mine: str, running: bool
) -> None:
    folder = home / "cache" / "gatekeeper"
    proc = holder(folder / held, said)
    try:
        assert heavy.another_running(folder / mine) is running
    finally:
        proc.kill()
        proc.wait()
    assert heavy.another_running(folder / mine) is False  # a lock nobody holds is no run


@pytest.mark.parametrize("value", ["nan", "inf", "-inf", ".inf"])
def test_queue_memory_limit_that_is_not_finite_is_refused(home: Path, value: str) -> None:
    configure(home, f"queue:\n  memory:\n    max_swap_used_mb: {value}\n")
    done = run("true")
    assert done.returncode == 2
    assert "`queue.memory.max_swap_used_mb`" in done.stderr and "a number from 0" in done.stderr


def test_queue_memory_marker_a_run_left_is_removed_and_a_held_one_kept(home: Path) -> None:
    folder = home / "cache" / "gatekeeper"
    folder.mkdir(parents=True)
    stale = folder / "heavy.111.lock"
    gone = subprocess.Popen(["true"])
    gone.wait()
    stale.write_text(
        f"{gone.pid}\n"
    )  # a pid that has ended: a live owner is never stale, whatever pid 123 is on a host
    proc = holder(folder / "heavy.222.lock", str(gone.pid))
    try:
        mine = folder / "heavy.999.lock"
        assert heavy.another_running(mine) is True  # the held marker is a run
        assert not stale.exists(), "a marker no run holds was left behind"
        assert (folder / "heavy.222.lock").exists()
    finally:
        proc.kill()
        proc.wait()
    assert heavy.another_running(folder / "heavy.999.lock") is False
    assert not (folder / "heavy.222.lock").exists()


def test_queue_memory_marker_runs_leave_none_behind(home: Path) -> None:
    configure(home, "queue:\n  memory:\n    min_available_mb: 10\n")
    for _ in range(3):
        assert run("true").returncode == 0
    run("true")  # each admission removes the markers of the runs that ended before it
    assert len(list((home / "cache" / "gatekeeper").glob("heavy.*.lock"))) <= 1


def test_queue_memory_marker_removed_before_its_lock_is_taken_again(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sweep can remove a marker between this run's open and its lock: the run opens it again, since a lock on
    an unlinked file shows no one."""
    folder = home / "cache" / "gatekeeper"
    folder.mkdir(parents=True)
    real = heavy.fcntl.flock
    swept: list[int] = []

    def flock(fd: int, op: int) -> None:
        if not swept:
            swept.append(fd)
            os.unlink(folder / f"heavy.{os.getpid()}.lock")  # the sweep wins the race once
        real(fd, op)

    monkeypatch.setattr(heavy.fcntl, "flock", flock)
    fd, path = heavy.take_marker()
    try:
        assert path.exists() and os.stat(path).st_ino == os.fstat(fd).st_ino
    finally:
        os.close(fd)
        path.unlink()


def test_landing_metrics_heavy_reports_its_wait_to_the_file_the_gatekeeper_names(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    waited = home / "waited"
    monkeypatch.setenv("GATEKEEPER_WAIT_FILE", str(waited))
    done = run(sys.executable, "-c", "import os; print(os.environ.get('GATEKEEPER_WAIT_FILE'))")
    assert done.returncode == 0 and done.stdout.strip() == "None"
    assert waited.read_text() == "0\n"
