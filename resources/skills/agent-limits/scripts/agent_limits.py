#!/usr/bin/env python3
"""agent-limits: run a command under an OS-level resource cap.

    agent-limits [--show] [--] <command> [args...]

Linux: `systemd-run --user --scope --slice=agents.slice` with MemoryHigh 70% and MemoryMax 80% of
total RAM and CPUWeight=50, so every agent on the host shares one slice. macOS: `taskpolicy -b`
(background CPU and disk priority, inherited by children; no memory cap).

AGENT_LIMITS_MEMORY_HIGH and AGENT_LIMITS_MEMORY_MAX override the two sizes (any systemd size,
`6G` or `75%`). `--show` prints what would be applied and runs nothing.

Exit codes: the command's own (the process is replaced by it); 2 usage; 3 the OS mechanism is
missing (one line on stderr naming the piece), since running without limits by surprise is what
this launcher exists to prevent.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys

SLICE = "agents.slice"
DEFAULT_HIGH = "70%"
DEFAULT_MAX = "80%"
CPU_WEIGHT = 50
MEMINFO = "/proc/meminfo"


class Missing(Exception):
    """The OS mechanism the launcher needs is not there."""


def meminfo_kb(key: str, path: str | None = None) -> int:
    path = path or MEMINFO
    with open(path) as handle:
        for line in handle:
            if line.startswith(f"{key}:"):
                return int(line.split()[1])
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


def command_line(system: str, env: dict[str, str], command: list[str]) -> list[str]:
    if system == "Linux":
        user_systemd_ok()
        high, top = limits(env)
        return [
            "systemd-run", "--user", "--scope", "--quiet", f"--slice={SLICE}",
            "-p", f"MemoryHigh={high}", "-p", f"MemoryMax={top}", "-p", f"CPUWeight={CPU_WEIGHT}",
            "--", *command,
        ]  # fmt: skip
    if system == "Darwin":
        if not shutil.which("taskpolicy"):
            raise Missing("taskpolicy not found on PATH")
        return ["taskpolicy", "-b", *command]
    raise Missing(f"no backend for {system}")


def show(system: str, env: dict[str, str]) -> str:
    if system == "Darwin":
        return "backend: taskpolicy -b (background CPU and disk priority; no memory cap)"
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
    except Missing as error:
        print(f"agent-limits: {error}", file=sys.stderr)
        return 3
    sys.stdout.flush()
    try:
        os.execvp(line[0], line)
    except OSError as error:
        print(f"agent-limits: cannot run {line[0]}: {error.strerror}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
