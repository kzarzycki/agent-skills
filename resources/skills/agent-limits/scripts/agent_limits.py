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

Exit codes: the command's own (the process is replaced by it); 2 usage or a config off its form; 3 the OS mechanism is
missing (one line on stderr naming the piece), since running without limits by surprise is what
this launcher exists to prevent.
"""

from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import heavy  # noqa: E402

SLICE = "agents.slice"
DEFAULT_HIGH = "70%"
DEFAULT_MAX = "80%"
CPU_WEIGHT = 50
MEMINFO = "/proc/meminfo"


class Missing(Exception):
    """The OS mechanism the launcher needs is not there."""


RUN_PREFIX = "GATEKEEPER_RUN_PREFIX"


def run_prefix(env: dict[str, str]) -> str | None:
    """The `GATEKEEPER_RUN_PREFIX` the agent gets: heavy.py, run by this Python, where ~/.agents/resources.yml sets
    `queue`; None where it doesn't, or where the caller already set a prefix of its own, which is kept.
    heavy.ConfigError where the file is off its form."""
    if env.get(RUN_PREFIX) or not heavy.queue_config():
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
        said = "backend: taskpolicy -b (background CPU and disk priority; no memory cap)"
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
    try:
        os.execvpe(line[0], line, env)
    except OSError as error:
        print(f"agent-limits: cannot run {line[0]}: {error.strerror}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
