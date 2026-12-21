#!/usr/bin/env python3
"""agent-limits: run a command under an OS-level resource cap.

    agent-limits [--show] [--] <command> [args...]

Linux: `systemd-run --user --scope --slice=agents.slice` with MemoryHigh 70% and MemoryMax 80% of
total RAM and CPUWeight=50 set on the slice itself (`systemctl --user set-property --runtime`), so every agent
on the host shares one cap. macOS: `taskpolicy -b`
(background CPU and disk priority, inherited by children; no memory cap).

AGENT_LIMITS_MEMORY_HIGH and AGENT_LIMITS_MEMORY_MAX override the two sizes (any systemd size,
`6G` or `75%`). `--show` prints what would be applied and what the slice holds now, and runs nothing.

When `~/.agents/resources.yml` sets `queue` (heavy.py), the agent gets `GATEKEEPER_RUN_PREFIX` naming
heavy.py, so every check the gatekeeper runs waits in the host's queue with no other step; a prefix
already set is kept, and without `queue` nothing is exported.

Exit codes: the command's own (on Linux the process is replaced by it); 86 the macOS watchdog killed it; 2 usage or a config off its form; 3 the OS mechanism is
missing (one line on stderr naming the piece), since running without limits by surprise is what
this launcher exists to prevent.
"""

from __future__ import annotations

import json
import os
import platform
import shlex
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import heavy

SLICE = "agents.slice"
DEFAULT_HIGH = "70%"
DEFAULT_MAX = "80%"
CPU_WEIGHT = 50
MEMINFO = "/proc/meminfo"
WATCHDOG_EXIT = 86  # keep equal to oom_rerun.WATCHDOG_EXIT
MARKER_ENV = "OOM_RERUN_MARKER"
DEFAULT_INTERVAL = 3.0
DEFAULT_GRACE = 10.0


class Missing(Exception):
    """The OS mechanism the launcher needs is not there."""


RUN_PREFIX = "GATEKEEPER_RUN_PREFIX"


def run_prefix(env: dict[str, str]) -> str | None:
    """The `GATEKEEPER_RUN_PREFIX` the agent gets: heavy.py, run by this Python, where ~/.agents/resources.yml sets
    `queue`; None where it doesn't, or where the caller already set a prefix of its own, which is kept.
    heavy.ConfigError where the file is off its form."""
    if env.get(RUN_PREFIX) or not (
        (queue := heavy.queue_config()).get("slots") or queue.get("memory")
    ):
        return None
    return shlex.join([sys.executable, str(Path(heavy.__file__).resolve())])


def meminfo_kb(key: str, path: str | None = None) -> int:
    path = path or MEMINFO
    try:
        with open(path) as handle:
            for line in handle:
                if line.startswith(f"{key}:"):
                    return int(line.split()[1])
    except (OSError, ValueError) as error:
        raise Missing(f"cannot read {key} from {path}: {error}") from error
    raise Missing(f"{path} has no {key}")


def limits(env: dict[str, str]) -> tuple[str, str]:
    return (
        env.get("AGENT_LIMITS_MEMORY_HIGH") or DEFAULT_HIGH,
        env.get("AGENT_LIMITS_MEMORY_MAX") or DEFAULT_MAX,
    )


def human(kb: int) -> str:
    return f"{kb / 1024 / 1024:.1f}G"


def resolve(size: str, total_kb: int) -> str:
    """A size as shown: a percentage with the bytes it comes to, else as given."""
    if size.endswith("%") and size[:-1].replace(".", "", 1).isdigit():
        return f"{size} of RAM ({human(int(total_kb * float(size[:-1]) / 100))})"
    return size


def user_systemd_ok() -> None:
    if not shutil.which("systemd-run"):
        raise Missing("systemd-run not found on PATH")
    if not shutil.which("systemctl"):
        raise Missing("systemctl not found on PATH")
    probe = subprocess.run(
        ["systemctl", "--user", "show-environment"], capture_output=True, check=False
    )
    if probe.returncode != 0:
        raise Missing("no user systemd (`systemctl --user` failed; is a user session running?)")


def slice_properties(env: dict[str, str]) -> list[str]:
    """`systemctl --user set-property --runtime agents.slice ...`: limits on the slice itself, since `-p` on a
    scope caps only that scope and the agents would not share one cap. The last launcher to start sets them."""
    high, top = limits(env)
    return [
        "systemctl", "--user", "set-property", "--runtime", SLICE,
        f"MemoryHigh={high}", f"MemoryMax={top}", f"CPUWeight={CPU_WEIGHT}",
    ]  # fmt: skip


def command_line(system: str, env: dict[str, str], command: list[str]) -> list[str]:
    if system == "Linux":
        user_systemd_ok()
        return ["systemd-run", "--user", "--scope", "--quiet", f"--slice={SLICE}", "--", *command]
    if system == "Darwin":
        if not shutil.which("taskpolicy"):
            raise Missing("taskpolicy not found on PATH")
        return ["taskpolicy", "-b", *command]
    raise Missing(f"no backend for {system}")


def slice_now() -> str:
    """What the slice holds right now (`systemctl --user show`), or why that is unknown."""
    try:
        done = subprocess.run(
            ["systemctl", "--user", "show", SLICE, "-p", "MemoryHigh", "-p", "MemoryMax", "-p", "CPUWeight"],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
    except OSError:
        return "unknown (no systemctl)"
    values = " ".join(done.stdout.split())
    return values if done.returncode == 0 and values else "unknown (no user systemd)"


def show(system: str, env: dict[str, str]) -> str:
    if system == "Darwin":
        said = (
            "backend: taskpolicy -b (background CPU and disk priority) under a memory-pressure watchdog "
            "(own process group, no RLIMIT_AS)"
        )
        return f"{said}\n{RUN_PREFIX}={prefix}" if (prefix := run_prefix(env)) else said
    if system != "Linux":
        raise Missing(f"no backend for {system}")
    total = meminfo_kb("MemTotal")
    high, top = limits(env)
    lines = [
        f"backend: systemd-run --user --scope --slice={SLICE}",
        f"MemoryHigh={resolve(high, total)}",
        f"MemoryMax={resolve(top, total)}",
        f"CPUWeight={CPU_WEIGHT}",
    ]
    lines.append(f"{SLICE} now: {slice_now()}")
    if prefix := run_prefix(env):
        lines.append(f"{RUN_PREFIX}={prefix}")
    if meminfo_kb("SwapTotal") == 0:
        lines.append(
            "warning: no swap, so MemoryHigh can only slow processes by freeing file cache; "
            "pressure turns into OOM kills sooner"
        )
    return "\n".join(lines)


# --- macOS watchdog ---------------------------------------------------------------------------


def group_rss_mb(pgid: int) -> float | None:
    """Resident memory of every process in a process group, MiB, from `ps`; None where `ps` fails."""
    said = heavy.probe(["ps", "-axo", "pgid=,rss="])
    if said is None:
        return None
    kib = 0
    for line in said.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit() and int(parts[0]) == pgid:
            kib += int(parts[1])
    return kib / 1024


class Watchdog:
    """The macOS memory watchdog's limits and probes (every probe injectable, so Linux CI runs each branch)."""

    def __init__(
        self,
        interval: float = DEFAULT_INTERVAL,
        grace: float = DEFAULT_GRACE,
        max_swap_used_mb: float | None = None,
        memory_max_mb: float | None = None,
        pressure: Callable[[], int | None] | None = None,
        swap: Callable[[], int | None] | None = None,
        rss: Callable[[int], float | None] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        say: Callable[[str], None] | None = None,
    ) -> None:
        self.interval, self.grace = interval, grace
        self.max_swap_used_mb, self.memory_max_mb = max_swap_used_mb, memory_max_mb
        self.pressure = pressure or heavy.pressure_level
        self.swap = swap or heavy.swap_used_mb
        self.rss = rss or group_rss_mb
        self.sleep = sleep
        self.say = say or (lambda text: print(text, file=sys.stderr, flush=True))
        self.warned = False

    def verdict(self, pgid: int) -> dict[str, object] | None:
        """The kill reason as a marker dict when a limit is past, else None (a `warn` is said once, never kills)."""
        level = self.pressure()
        if level is not None and level >= 4:
            return {"reason": "memory-pressure-critical", "level": level}
        swap = self.swap() if self.max_swap_used_mb is not None else None
        if swap is not None and self.max_swap_used_mb is not None and swap > self.max_swap_used_mb:
            return {
                "reason": "swap",
                "swap_used_mb": swap,
                "max_swap_used_mb": self.max_swap_used_mb,
            }
        rss = self.rss(pgid) if self.memory_max_mb is not None else None
        if rss is not None and self.memory_max_mb is not None and rss > self.memory_max_mb:
            return {"reason": "rss", "rss_mb": round(rss), "memory_max_mb": self.memory_max_mb}
        if level is not None and level >= 2 and not self.warned:
            self.warned = True
            self.say("agent-limits: macOS memory pressure is warn; not killing yet")
        elif level is not None and level < 2:
            self.warned = False
        return None


def watchdog_settings(env: dict[str, str]) -> Watchdog:
    """The watchdog from AGENT_LIMITS_WATCHDOG_INTERVAL, _KILL_GRACE, _MAX_SWAP_USED_MB and _MEMORY_MAX_MB; the swap
    ceiling defaults to `queue.memory.max_swap_used_mb`. heavy.ConfigError for a value that is not a number."""

    def value(name: str) -> float | None:
        if not (raw := env.get(name)):
            return None
        try:
            return heavy.number(float(raw), name, False)
        except ValueError:
            raise heavy.ConfigError(f"{name} must be a number, not {raw!r}") from None

    swap = value("AGENT_LIMITS_MAX_SWAP_USED_MB")
    if swap is None:
        swap = heavy.queue_config().get("memory", {}).get("max_swap_used_mb")
    return Watchdog(
        interval=max(0.01, value("AGENT_LIMITS_WATCHDOG_INTERVAL") or DEFAULT_INTERVAL),
        grace=DEFAULT_GRACE if (grace := value("AGENT_LIMITS_KILL_GRACE")) is None else grace,
        max_swap_used_mb=swap,
        memory_max_mb=value("AGENT_LIMITS_MEMORY_MAX_MB"),
    )


def killpg(pgid: int, sig: int) -> None:
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def terminate(proc: subprocess.Popen[bytes], dog: Watchdog) -> None:
    """SIGTERM the child's process group, SIGKILL it once the grace has passed."""
    killpg(proc.pid, signal.SIGTERM)
    deadline = time.monotonic() + dog.grace
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        dog.sleep(min(0.1, dog.grace))
    killpg(proc.pid, signal.SIGKILL)  # stragglers of the group too, the leader having exited or not
    proc.wait()


def write_marker(
    env: dict[str, str], marker: dict[str, object], say: Callable[[str], None]
) -> None:
    line = json.dumps({"event": "oom-kill", "source": "agent-limits", **marker}, sort_keys=True)
    say(f"agent-limits: oom-kill {line}")
    if path := env.get(MARKER_ENV):
        try:
            Path(path).write_text(line + "\n")
        except OSError as error:
            say(f"agent-limits: cannot write {path}: {error.strerror}")


def foreground(pgid: int) -> None:
    """Give a process group the terminal when stdin is one (SIGTTOU ignored meanwhile), so an interactive
    agent in its own group still reads the keyboard."""
    try:
        if os.isatty(0):
            old = signal.signal(signal.SIGTTOU, signal.SIG_IGN)
            try:
                os.tcsetpgrp(0, pgid)
            finally:
                signal.signal(signal.SIGTTOU, old)
    except OSError:
        pass


def watch(line: list[str], env: dict[str, str], dog: Watchdog) -> int:
    """Run `line` in its own process group and watch it: the command's exit code, else WATCHDOG_EXIT after a kill."""

    def own_group() -> None:
        os.setpgid(0, 0)

    proc = subprocess.Popen(line, env=env, preexec_fn=own_group)  # noqa: PLW1509
    parent = os.getpgrp()
    foreground(proc.pid)

    def forward(sig: int, _frame: object) -> None:
        killpg(proc.pid, sig)

    old = {
        sig: signal.signal(sig, forward) for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
    }
    try:
        while proc.poll() is None:
            if (marker := dog.verdict(proc.pid)) is not None:
                terminate(proc, dog)
                write_marker(env, marker, dog.say)
                return WATCHDOG_EXIT
            dog.sleep(dog.interval)
        code = proc.returncode
        return 128 - code if code < 0 else code
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)
        foreground(parent)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    system = platform.system()
    env = dict(os.environ)
    try:
        if args[:1] == ["--show"]:
            print(show(system, env))
            return 0
        if args[:1] == ["--"]:
            args = args[1:]
        if not args:
            print("usage: agent-limits [--show] [--] <command> [args...]", file=sys.stderr)
            return 2
        line = command_line(system, env, args)
        prefix = run_prefix(env)
        dog = watchdog_settings(env) if system == "Darwin" else None
    except heavy.ConfigError as error:
        print(f"agent-limits: {error}", file=sys.stderr)
        return 2
    except Missing as error:
        print(f"agent-limits: {error}", file=sys.stderr)
        return 3
    if prefix:
        env[RUN_PREFIX] = prefix
    sys.stdout.flush()
    if system == "Linux":
        set_slice = subprocess.run(
            slice_properties(env), capture_output=True, text=True, check=False
        )
        if set_slice.returncode != 0:
            detail = (set_slice.stderr.strip().splitlines() or ["failed"])[-1]
            print(f"agent-limits: cannot set limits on {SLICE}: {detail}", file=sys.stderr)
            return 3
    if dog is not None:
        try:
            return watch(line, env, dog)
        except OSError as error:
            print(f"agent-limits: cannot run {line[0]}: {error.strerror}", file=sys.stderr)
            return 3
    try:
        os.execvpe(line[0], line, env)
    except OSError as error:
        print(f"agent-limits: cannot run {line[0]}: {error.strerror}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
