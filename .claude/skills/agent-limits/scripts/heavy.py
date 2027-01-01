#!/usr/bin/env python3
"""heavy: run one command through this host's optional queue.

    heavy [--plan] [--needs-mb N] [--] <command> [args...]

The queue is personal and off by default: `~/.agents/resources.yml` turns each part on by itself.

    queue:
      slots: 2                  # at most this many heavy runs at once on the host
      memory:                   # wait for free memory while another heavy run is running
        min_available_mb: 4096
        max_swap_used_mb: 2048
      lock_dir: /Users/Shared/agent-queue   # optional: where the slot files live (shared by local accounts)

- `queue.lock_dir` names the folder of the slot and run-marker files (an absolute path, `~` expanded)
  in place of `${XDG_CACHE_HOME:-~/.cache}/gatekeeper/`, so two OS accounts on one machine share one
  count. It is created when missing (mode 1777: every account may add files, only an owner may remove
  its own) and each file is opened mode 0666 whatever the umask. The lock is a kernel `flock`, so a
  slot another account holds reads as held; a pid in a file that signals `EPERM` is alive, never stale.
- On macOS a run also waits while another heavy run holds the queue and the kernel's memory pressure
  is `warn` (2) or `critical` (4) (`sysctl kern.memorystatus_vm_pressure_level`, else
  `memory_pressure -Q`), naming the level and the compressor's size in the wait line. As for every memory
  wait, it ends once the runs ahead finish.
- `queue.slots` takes the first free of `gate.1.lock` .. `gate.<slots>.lock` in
  `${XDG_CACHE_HOME:-~/.cache}/gatekeeper/` (an exclusive flock, with the holder's pid in the file),
  the path and format older packs use, so old and new packs on one host share one count. It exports
  `LOOP_GATE_SLOT_HELD=<that lock>` and, unless the command already has a positive one,
  `GATE_JOBS=<cores // slots>` (at least 1), so a parallel runner stays within its share.
- `queue.memory` waits, before the run starts, while another heavy run holds the queue and free
  memory is under `min_available_mb` or swap in use over `max_swap_used_mb`; a run with nothing
  else running starts at once, so the wait always ends once the runs ahead finish. Free memory is
  the room in the nearest cgroup that caps memory (`memory.max` minus `memory.current`, walking up
  from this process's cgroup to the first ancestor whose `memory.max` is not `max`, such as
  agent-limits' `agents.slice`), else the host's (`MemAvailable` in /proc/meminfo, else macOS's
  `vm_stat`), so a run is never admitted into room the slice cap would then kill it in. Without
  `queue.slots` it takes no slot: a `heavy.<pid>.lock` beside the slots marks it as running.
- `--needs-mb N` replaces `min_available_mb` for this run alone, where the queue is on; the other
  rules stand (SKILL.md).
- A host child's `LOOP_HEAVY_LOCK=<path>` (one lock per lead) is taken first, so a lead's
  parallel workers run one heavy command at a time.
- A command under an admitted run (`LOOP_HEAVY_ADMITTED=1`) runs at once, since it would wait on
  its own parent. Every lock is inherited by the command, which replaces this process, so the
  queue stays held until the command and everything it starts have exited.

A wait says one `heavy: waiting ...` line on stderr when it begins and again every minute, so a
log watcher never reads the queue as a hang. `--plan` prints what the queue would do and runs
nothing. The gatekeeper runs its checks behind `GATEKEEPER_RUN_PREFIX`; agent-limits sets it to
this script when `queue` is set.

The machine keys this replaces (`host.heavy_wrapper`, `host.min_available_mb`,
`host.max_swap_used_mb`, `host.load_wait_seconds` in `~/.agents/loop.local.yml`) are refused with
one line naming their new home (MIGRATING.md).

Exit codes: the command's own (this process becomes it); 2 usage or a config off its form;
127 the command can't be started.

Test seams: `RESOURCES_MEMINFO`, `RESOURCES_SELF_CGROUP` and `RESOURCES_CGROUP_ROOT` name another
/proc/meminfo, /proc/self/cgroup and /sys/fs/cgroup.
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import math
import os
import platform
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

SLOT_HELD = "LOOP_GATE_SLOT_HELD"
ADMITTED = "LOOP_HEAVY_ADMITTED"
LEAD_LOCK = "LOOP_HEAVY_LOCK"
SLOT_FOLDER = "gatekeeper"
SAY_SECONDS = 60.0
POLL_SECONDS = 0.2
WAITING = "waiting"
MIGRATING = "MIGRATING.md"
# the machine keys this module replaced, by ~/.agents/loop.local.yml `host.<key>`, with their new home
OLD_KEYS = {
    "heavy_wrapper": "GATEKEEPER_RUN_PREFIX (agent-limits sets it to heavy when ~/.agents/resources.yml has `queue`)",
    "min_available_mb": "~/.agents/resources.yml `queue.memory.min_available_mb`",
    "max_swap_used_mb": "~/.agents/resources.yml `queue.memory.max_swap_used_mb`",
    "load_wait_seconds": "nothing: a memory wait ends once the runs ahead finish, so remove it",
}
MEMORY_KEYS = ("min_available_mb", "max_swap_used_mb")
NEEDED = "needs_mb"  # set in a run's memory limits when --needs-mb gave its floor
USAGE = "usage: heavy [--plan] [--needs-mb N] [--] <command> [args...]"
QUEUE_KEYS = ("slots", "memory", "lock_dir")
PRESSURE_NAMES = {1: "normal", 2: "warn", 4: "critical"}
PRESSURE_WAIT = 2  # macOS memory pressure from this level (warn) holds a run
# the shared queue folder queue.lock_dir names, set by admit() for this process (None: the default folder)
lock_dir: Path | None = None


class ConfigError(Exception):
    """A config file this module reads is off its form; the message is one line naming the fix."""


# --- config -----------------------------------------------------------------------------------


def scalar(text: str) -> Any:
    """A YAML scalar as this module reads one: null, a boolean, a whole or decimal number, else a string."""
    text = text.strip()
    if text in ("", "~", "null"):
        return None
    if text in ("true", "false"):
        return text == "true"
    if len(text) > 1 and text[0] == text[-1] and text[0] in "'\"":
        return text[1:-1]
    for kind in (int, float):
        with contextlib.suppress(ValueError):
            return kind(text)
    return text


def block_map(text: str) -> dict[str, Any]:
    """The nested block mappings of a YAML file (`key: value`, `key:` opening a deeper map), with no
    dependency beyond Python, since agent-limits starts from a bare `python3`. A list item or a line
    this does not read is kept opaque under its key, never guessed at."""
    root: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, root)]
    for raw in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).rstrip()
        if not line.strip() or line.lstrip().startswith("- "):
            continue
        indent = len(line) - len(line.lstrip())
        match = re.fullmatch(r"([A-Za-z_][\w.-]*)\s*:(?:\s+(.*))?", line.strip())
        if not match:
            continue
        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1] if stack else root
        key, value = match[1], match[2]
        if value is None or not value.strip():
            parent[key] = {}
            stack.append((indent, parent[key]))
        else:
            parent[key] = scalar(value)
    return _empty_to_none(root)


def _empty_to_none(node: dict[str, Any]) -> dict[str, Any]:
    """`key:` with nothing under it reads as null, as YAML reads it."""
    return {k: (_empty_to_none(v) or None) if isinstance(v, dict) else v for k, v in node.items()}


def agents_dir() -> Path:
    return Path.home() / ".agents"


def config_path() -> Path:
    return agents_dir() / "resources.yml"


def number(value: Any, where: str, positive: bool) -> float:
    """`value` as a limit: finite, from 0 (above 0 where `positive`), since `nan` or `inf` would compare false
    with every reading and so never hold a run."""
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or value < 0
        or (positive and value == 0)
    ):
        kind = "a positive number" if positive else "a number from 0"
        raise ConfigError(f"{where} must be {kind}, not {value!r}")
    return float(value)


def queue_config(path: Path | None = None) -> dict[str, Any]:
    """`~/.agents/resources.yml`'s `queue`, checked: {} where the file, the key or both parts are
    absent; else `slots` (a whole number from 1), `memory` ({min_available_mb, max_swap_used_mb},
    either one) and `lock_dir` (an absolute path, `~` expanded), each only when set. Anything else is refused naming the file and the key."""
    path = path or config_path()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path} can't be read ({exc})") from None
    data = block_map(text)
    for key in data:
        if key != "queue":
            raise ConfigError(f"{path} has an unknown key `{key}`: it takes `queue`")
    queue = data.get("queue")
    if queue is None:
        return {}
    if not isinstance(queue, dict):
        raise ConfigError(f"{path}'s `queue` must be a map of `slots` and `memory`, not {queue!r}")
    found: dict[str, Any] = {}
    for key, value in queue.items():
        where = f"{path}'s `queue.{key}`"
        if key not in QUEUE_KEYS:
            raise ConfigError(
                f"{path}'s `queue` has an unknown key `{key}`: it takes `slots`, `memory` and `lock_dir`"
            )
        if value is None:
            continue
        if key == "lock_dir":
            if not isinstance(value, str) or not value.strip():
                raise ConfigError(f"{where} must be a non-empty path, not {value!r}")
            folder_path = Path(value.strip()).expanduser()
            if not folder_path.is_absolute():
                raise ConfigError(
                    f"{where} must be an absolute path (or start with ~), not {value!r}"
                )
            found["lock_dir"] = str(folder_path)
            continue
        if key == "slots":
            if type(value) is not int or value < 1:
                raise ConfigError(f"{where} must be a whole number from 1, not {value!r}")
            found["slots"] = value
            continue
        if not isinstance(value, dict):
            raise ConfigError(
                f"{where} must be a map of {' and '.join(MEMORY_KEYS)}, not {value!r}"
            )
        memory: dict[str, float] = {}
        for name, limit in value.items():
            if name not in MEMORY_KEYS:
                raise ConfigError(
                    f"{where} has an unknown key `{name}`: it takes {' and '.join(MEMORY_KEYS)}"
                )
            if limit is not None:
                memory[name] = number(
                    limit, f"{path}'s `queue.memory.{name}`", name == "min_available_mb"
                )
        if memory:
            found["memory"] = memory
    return found


def refuse_old_keys(path: Path | None = None) -> None:
    """Refuse a key of OLD_KEYS in `~/.agents/loop.local.yml`'s `host:` with one line naming its
    new home and MIGRATING.md, since no backward compatibility is kept for it."""
    path = path or agents_dir() / "loop.local.yml"
    try:
        host = block_map(path.read_text(encoding="utf-8")).get("host")
    except (OSError, UnicodeDecodeError):
        return
    if not isinstance(host, dict):
        return
    for key, home in OLD_KEYS.items():
        if key in host:
            raise ConfigError(
                f"{path}'s `host.{key}` is gone (#4757): moved to {home}; see {MIGRATING}"
            )


# --- memory -----------------------------------------------------------------------------------


def meminfo_path() -> str:
    return os.environ.get("RESOURCES_MEMINFO") or "/proc/meminfo"


def meminfo() -> dict[str, int]:
    """/proc/meminfo in kB, by name; {} where it can't be read (macOS)."""
    with contextlib.suppress(OSError, ValueError, IndexError), open(meminfo_path()) as info:
        return {
            name: int(rest.split()[0])
            for name, _, rest in (line.partition(":") for line in info)
            if rest.strip()
        }
    return {}


def capping_cgroup() -> Path | None:
    """The nearest cgroup that caps this process's memory: from its own cgroup (cgroup v2's `0::<path>` line)
    up to the root, the first whose `memory.max` is not `max`. A memory cap set on agent-limits' slice sits on
    the slice, not on each agent's scope, so a scope's own `memory.max` alone would read as no cap."""
    root = Path(os.environ.get("RESOURCES_CGROUP_ROOT") or "/sys/fs/cgroup")
    try:
        lines = (
            Path(os.environ.get("RESOURCES_SELF_CGROUP") or "/proc/self/cgroup")
            .read_text()
            .splitlines()
        )
    except OSError:
        return None
    own = next((line[3:] for line in lines if line.startswith("0::")), None)
    if own is None:
        return None
    here = root / own.strip().lstrip("/")
    while True:
        with contextlib.suppress(OSError):
            if (here / "memory.max").read_text().strip() != "max":
                return here
        if here == root or root not in here.parents:
            return None
        here = here.parent


def available_mb() -> int | None:
    """Free memory in whole MiB: the room left in the capping cgroup (capping_cgroup), else the host's
    MemAvailable (MemFree + Buffers + Cached on an old kernel), else macOS's free, inactive and speculative
    pages; None where none can be read."""
    if (group := capping_cgroup()) is not None:
        with contextlib.suppress(OSError, ValueError):
            top = int((group / "memory.max").read_text())
            used = int((group / "memory.current").read_text())
            return max(0, top - used) // (1 << 20)
    kib = meminfo()
    if "MemAvailable" in kib:
        return kib["MemAvailable"] // 1024
    if "MemFree" in kib:
        return (kib["MemFree"] + kib.get("Buffers", 0) + kib.get("Cached", 0)) // 1024
    with contextlib.suppress(OSError, subprocess.SubprocessError, ValueError):
        said = subprocess.run(["vm_stat"], capture_output=True, text=True, check=False).stdout
        if size := re.search(r"page size of (\d+) bytes", said):
            hits = [
                int(hit[1])
                for label in ("Pages free", "Pages inactive", "Pages speculative")
                if (hit := re.search(rf"^{label}:\s*(\d+)\.", said, re.MULTILINE))
            ]
            if hits:
                return sum(hits) * int(size[1]) // (1 << 20)
    return None


def probe(command: list[str]) -> str | None:
    """A command's stdout, None where it is missing or fails: the one seam of the macOS probes."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, check=False, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def parse_pressure(text: str) -> int | None:
    """The kernel's memory pressure level from `sysctl -n kern.memorystatus_vm_pressure_level` (1, 2 or 4),
    or from `memory_pressure -Q` (a line naming normal, warn or critical); None for neither."""
    text = text.strip()
    if text.isdigit():
        return int(text) if int(text) in PRESSURE_NAMES else None
    for level, name in PRESSURE_NAMES.items():
        if re.search(rf"\b{name}\b", text, re.IGNORECASE):
            return level
    return None


def pressure_level() -> int | None:
    """macOS's memory pressure level (1 normal, 2 warn, 4 critical), None where neither probe answers."""
    for command in (
        ["sysctl", "-n", "kern.memorystatus_vm_pressure_level"],
        ["memory_pressure", "-Q"],
    ):
        if (said := probe(command)) is not None and (level := parse_pressure(said)) is not None:
            return level
    return None


def compressor_mb(text: str | None = None) -> int | None:
    """Memory the macOS compressor occupies, in whole MiB, from `vm_stat` (`Pages occupied by compressor`);
    None where it can't be read."""
    said = text if text is not None else probe(["vm_stat"])
    if not said or not (size := re.search(r"page size of (\d+) bytes", said)):
        return None
    if pages := re.search(r"^Pages occupied by compressor:\s*(\d+)\.", said, re.MULTILINE):
        return int(pages[1]) * int(size[1]) // (1 << 20)
    return None


def pressure_wait_reason() -> str | None:
    """Why a run waits for macOS memory pressure now, None when it is normal or unreadable."""
    level = pressure_level()
    if level is None or level < PRESSURE_WAIT:
        return None
    compressed = compressor_mb()
    extra = f", compressor {compressed} MiB" if compressed is not None else ""
    return f"macOS memory pressure {PRESSURE_NAMES[level]} (level {level}){extra}"


def swap_used_mb() -> int | None:
    """Swap in use in whole MiB: /proc/meminfo, else macOS's `sysctl vm.swapusage`; None for neither."""
    kib = meminfo()
    if "SwapTotal" in kib and "SwapFree" in kib:
        return (kib["SwapTotal"] - kib["SwapFree"]) // 1024
    with contextlib.suppress(OSError, subprocess.SubprocessError, ValueError):
        said = subprocess.run(
            ["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True, check=False
        ).stdout
        if used := re.search(r"used = ([\d.]+)M", said):
            return int(float(used[1]))
    return None


def memory_wait_reason(memory: dict[str, float]) -> str | None:
    """Why a run waits for memory now, None when it may start."""
    if (reason := pressure_wait_reason()) is not None:
        return reason
    if (floor := memory.get("min_available_mb")) is not None:
        free = available_mb()
        if free is not None and free < floor:
            own = " (--needs-mb)" if memory.get(NEEDED) else ""
            return f"free memory {free} MiB < {floor:g} MiB{own}"
    if (ceiling := memory.get("max_swap_used_mb")) is not None:
        swap = swap_used_mb()
        if swap is not None and swap > ceiling:
            return f"swap used {swap} MiB > {ceiling:g} MiB"
    return None


# --- the queue --------------------------------------------------------------------------------


def folder() -> Path:
    if lock_dir is not None:
        return lock_dir
    cache = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.environ.get("HOME", "~"), ".cache")
    return Path(cache) / SLOT_FOLDER


def slot_path(number: int) -> Path:
    return folder() / f"gate.{number}.lock"


def make_folder() -> None:
    """Create the queue folder. A shared one (queue.lock_dir) is made mode 1777, whatever the umask, so every
    local account can add its files and none can remove another's; the default one stays the user's own."""
    folder().mkdir(parents=True, exist_ok=True)
    if lock_dir is not None:
        with contextlib.suppress(OSError):  # a folder another account made keeps its mode
            os.chmod(lock_dir, 0o1777)


def open_shared(path: Path | str, flags: int) -> int:
    """Open a queue file, creating it mode 0666 when it is new (fchmod, since the umask would trim it) so another
    account can open it. An existing file is opened without O_CREAT, which Linux's protected_regular refuses on
    a file another account owns in a sticky folder."""
    while True:
        try:
            return os.open(path, flags)
        except FileNotFoundError:
            pass
        try:
            fd = os.open(path, flags | os.O_CREAT | os.O_EXCL, 0o666)
        except FileExistsError:
            continue
        with contextlib.suppress(OSError):
            os.fchmod(fd, 0o666)
        return fd


def pid_alive(pid: int) -> bool:
    """Whether a process runs: `EPERM` from the signal-0 probe means it runs under another account."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError as exc:
        return exc.errno == errno.EPERM
    return True


def write_state(fd: int, text: str) -> None:
    with contextlib.suppress(OSError):
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, text.encode())


def held_by_other(path: Path) -> str | None:
    """What `path` says when another process holds its exclusive lock, None when nobody does."""
    try:
        probe = os.open(path, os.O_RDONLY)
    except OSError:
        return None
    try:
        try:
            fcntl.flock(probe, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            with contextlib.suppress(OSError):
                return os.read(probe, 64).decode(errors="replace").strip()
            return ""
        fcntl.flock(probe, fcntl.LOCK_UN)
        return None
    finally:
        os.close(probe)


def rank(path: Path) -> tuple[int, int]:
    """A queue lock's order: slots by number, then run markers by pid, so of two waiters the first one wins."""
    if hit := re.fullmatch(r"gate\.(\d+)\.lock", path.name):
        return 0, int(hit[1])
    if hit := re.fullmatch(r"heavy\.(\d+)\.lock", path.name):
        return 1, int(hit[1])
    return 2, 0


def another_running(mine: Path) -> bool:
    """Whether another heavy run holds the queue: a slot or run marker locked by someone else whose file
    says it runs, or one still waiting ahead of `mine`, so two waiters never admit each other at once. Run markers
    no run holds any more are removed on the way (remove_stale)."""
    running = False
    for path in folder().glob("*.lock"):
        if path == mine or rank(path)[0] == 2:
            continue
        said = held_by_other(path)
        if said is None:
            if rank(path)[0] == 1:
                remove_stale(path)  # every poll sweeps, so markers never pile up
            continue
        running = running or said != WAITING or rank(path) < rank(mine)
    return running


def say(text: str) -> None:
    print(f"heavy: {text}", file=sys.stderr, flush=True)


class Sayer:
    """Says a wait when it begins and again every SAY_SECONDS, never more often."""

    def __init__(self) -> None:
        self.next = 0.0

    def __call__(self, text: str) -> None:
        if time.monotonic() >= self.next:
            self.next = time.monotonic() + SAY_SECONDS
            say(text)


def take_lead_lock(env: dict[str, str]) -> int | None:
    """Hold the lead's lock (LEAD_LOCK) when one is named: blocking in the kernel, saying the wait."""
    if not (lock := env.pop(LEAD_LOCK, "")):
        return None
    Path(lock).parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        text = f"waiting for the lead's heavy lock {lock}"
        say(text)
        stop = threading.Event()

        def again() -> None:
            while not stop.wait(SAY_SECONDS):
                say(text)

        threading.Thread(target=again, daemon=True).start()
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        finally:
            stop.set()
    return fd


def take_slot(slots: int, sayer: Sayer) -> tuple[int, Path]:
    """The first free slot of 1..slots, polling until one frees: its fd and path."""
    while True:
        for number in range(1, slots + 1):
            fd = open_shared(slot_path(number), os.O_WRONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                continue
            return fd, slot_path(number)
        sayer(f"waiting for a host slot (queue.slots {slots}, all held)")
        time.sleep(POLL_SECONDS)


def remove_stale(path: Path) -> None:
    """Remove a run marker its run left behind (nobody holds its lock), holding the lock while it unlinks, so a
    marker taken meanwhile is never removed under its run (take_marker checks it still has the file)."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with contextlib.suppress(OSError):
            owner = os.read(fd, 64).decode(errors="replace").strip()
            if owner.isdigit() and pid_alive(int(owner)):
                return  # EPERM too: a run of another account is never stale
            os.unlink(path)
    except BlockingIOError:
        pass
    finally:
        os.close(fd)


def take_marker() -> tuple[int, Path]:
    """A run marker for a memory-only queue: it takes no slot, but shows the run to the next waiter. The next
    waiter removes it once the run has ended (remove_stale), so markers never pile up; a marker removed between
    this run's open and its lock is opened again, since a lock on an unlinked file shows no one."""
    path = folder() / f"heavy.{os.getpid()}.lock"
    while True:
        fd = open_shared(path, os.O_WRONLY)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            if os.stat(path).st_ino == os.fstat(fd).st_ino:
                return fd, path
        except FileNotFoundError:
            pass
        os.close(fd)


def wait_for_memory(memory: dict[str, float], mine: Path, sayer: Sayer) -> None:
    """Wait while another run holds the queue and memory is outside its limits (memory_wait_reason)."""
    while another_running(mine) and (reason := memory_wait_reason(memory)):
        sayer(f"waiting for memory: {reason}")
        time.sleep(POLL_SECONDS)


def queue_is_on(queue: dict[str, Any]) -> bool:
    return bool(queue.get("slots") or queue.get("memory"))


def with_need(queue: dict[str, Any], needs_mb: float | None) -> dict[str, Any]:
    """`queue` for a run that says it needs `needs_mb`: its memory floor replaced; a queue that is off stays off."""
    if needs_mb is None or not queue_is_on(queue):
        return queue
    memory = {**queue.get("memory", {}), "min_available_mb": needs_mb, NEEDED: True}
    return {**queue, "memory": memory}


def plan(queue: dict[str, Any], needs_mb: float | None = None) -> str:
    if not queue_is_on(queue):
        unused = "" if needs_mb is None else f" (--needs-mb {needs_mb:g} has no effect)"
        return (
            f"heavy: queue off ({config_path()} sets no `queue`): every run starts at once{unused}"
        )
    queue = with_need(queue, needs_mb)
    parts = [f"slots {queue['slots']}" if "slots" in queue else "no slots"]
    if "lock_dir" in queue:
        parts.append(f"lock_dir {queue['lock_dir']}")
    if memory := queue.get("memory"):
        limits = [
            f"{k} {memory[k]:g}"
            + (" (--needs-mb)" if k == "min_available_mb" and memory.get(NEEDED) else "")
            for k in MEMORY_KEYS
            if k in memory
        ]
        parts.append("memory " + ", ".join(limits))
    return f"heavy: {'; '.join(parts)}"


def admit(queue: dict[str, Any], env: dict[str, str]) -> list[int]:
    """Take what the queue asks for this run, in order: the lead lock, a slot or a run marker, then the memory
    wait; the fds to keep open across exec, and `env` given what the command reads."""
    global lock_dir
    lock_dir = Path(shared) if (shared := queue.get("lock_dir")) else None
    fds: list[int] = []
    if (lead := take_lead_lock(env)) is not None:
        fds.append(lead)
    slots, memory = queue.get("slots"), queue.get("memory")
    if not (slots or memory):
        env[ADMITTED] = "1"
        return fds
    make_folder()
    sayer = Sayer()
    fd, path = take_slot(slots, sayer) if slots else take_marker()
    fds.append(fd)
    if memory or platform.system() == "Darwin":
        write_state(fd, f"{WAITING}\n")
        wait_for_memory(memory or {}, path, sayer)
    write_state(fd, f"{os.getpid()}\n")
    env[ADMITTED] = "1"
    if slots:
        env[SLOT_HELD] = str(path)
        jobs = env.get("GATE_JOBS", "")
        if not (jobs.isdigit() and int(jobs) >= 1):
            env["GATE_JOBS"] = str(max(1, (os.cpu_count() or 1) // slots))
    return fds


# the gatekeeper names a file here to learn how long a run waited for this queue (its landing timing)
WAIT_FILE = "GATEKEEPER_WAIT_FILE"


def report_wait(path: str, seconds: float) -> None:
    """Write the seconds this run waited to `path`; a failure to write it is no failure of the run."""
    try:
        Path(path).write_text(f"{round(seconds)}\n")
    except OSError:
        pass


def parse_args(args: list[str]) -> tuple[bool, float | None, list[str]]:
    """heavy's own options, which come before the command: --plan, --needs-mb N and the closing `--`."""
    show, needs_mb = False, None
    while args[:1] in (["--plan"], ["--needs-mb"]):
        option, args = args[0], args[1:]
        if option == "--plan":
            show = True
            continue
        if not args:
            raise ConfigError(f"--needs-mb takes a number of MB; {USAGE}")
        needs_mb, args = number(scalar(args[0]), "--needs-mb", True), args[1:]
    if args[:1] == ["--"]:
        args = args[1:]
    return show, needs_mb, args


def main(argv: list[str] | None = None) -> int:
    try:
        show, needs_mb, args = parse_args(list(sys.argv[1:] if argv is None else argv))
        refuse_old_keys()
        queue = queue_config()
    except ConfigError as exc:
        print(f"heavy: {exc}", file=sys.stderr)
        return 2
    if show:
        if args:
            print(
                "heavy: --plan takes no command: it prints the queue and runs nothing",
                file=sys.stderr,
            )
            return 2
        print(plan(queue, needs_mb))
        return 0
    if not args:
        print(USAGE, file=sys.stderr)
        return 2
    queue = with_need(queue, needs_mb)
    env = dict(os.environ)
    waited = env.pop(WAIT_FILE, None)
    began = time.monotonic()
    fds = [] if env.get(ADMITTED) == "1" else admit(queue, env)
    if waited:
        report_wait(waited, time.monotonic() - began)
    for fd in fds:
        os.set_inheritable(fd, True)
    sys.stdout.flush()
    try:
        os.execvpe(args[0], args, env)
    except OSError as exc:
        print(f"heavy: {args[0]} can't run: {exc.strerror or exc}", file=sys.stderr)
        return 127


if __name__ == "__main__":
    sys.exit(main())
