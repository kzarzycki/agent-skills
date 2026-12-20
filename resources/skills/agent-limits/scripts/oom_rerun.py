#!/usr/bin/env python3
"""oom-rerun: run a command, and rerun it once when the OOM killer ended it.

    oom-rerun <command> [args...]

A run counts as OOM-killed only when it exited 137 (SIGKILL) and the `oom_kill` count in the
slice's `memory.events` rose during it; any other failure, and a host with no readable
`memory.events`, is never rerun, since a rerun of a failure the cap did not cause only repeats it.
The rerun is announced on stderr as one `oom-rerun:` line. The exit code is the last run's.

The macOS watchdog of agent-limits has no cgroup: it exits `WATCHDOG_EXIT` (86) after it killed the command for
memory, writing a JSON line to the file `OOM_RERUN_MARKER` names (set here for the command), and that pair
is rerun once as well.

The file is the `agents.slice` one of the user's systemd; OOM_RERUN_MEMORY_EVENTS names another.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile

KILLED = 137
WATCHDOG_EXIT = 86  # keep equal to agent_limits.WATCHDOG_EXIT
MARKER_ENV = "OOM_RERUN_MARKER"


def events_path(env: dict[str, str], uid: int) -> str:
    return env.get("OOM_RERUN_MEMORY_EVENTS") or (
        f"/sys/fs/cgroup/user.slice/user-{uid}.slice/user@{uid}.service/agents.slice/memory.events"
    )


def oom_kills(path: str) -> int | None:
    try:
        with open(path) as handle:
            for line in handle:
                key, _, value = line.partition(" ")
                if key == "oom_kill":
                    return int(value)
    except (OSError, ValueError):
        return None
    return None


def attempt(command: list[str], env: dict[str, str] | None) -> tuple[int, bool]:
    """One run of the command, with a marker file of its own named in OOM_RERUN_MARKER: its exit code and whether
    agent-limits' watchdog wrote the marker."""
    with tempfile.TemporaryDirectory() as scratch:
        marker = os.path.join(scratch, "oom-kill.json")
        child_env = {**(env if env is not None else os.environ), MARKER_ENV: marker}
        code = subprocess.run(command, check=False, env=child_env).returncode
        return code, os.path.exists(marker) and os.path.getsize(marker) > 0


def run(command: list[str], env: dict[str, str] | None = None, uid: int | None = None) -> int:
    path = events_path(
        env if env is not None else dict(os.environ), os.getuid() if uid is None else uid
    )
    before = oom_kills(path)
    code, marked = attempt(command, env)
    after = oom_kills(path)
    if code == WATCHDOG_EXIT and marked:
        print(
            "oom-rerun: killed by agent-limits' memory watchdog; rerunning once: "
            + " ".join(command),
            file=sys.stderr,
        )
        return attempt(command, env)[0]
    if code in (KILLED, -9) and before is not None and after is not None and after > before:
        print(
            f"oom-rerun: killed by the OOM killer (oom_kill {before} -> {after}); rerunning once: "
            + " ".join(command),
            file=sys.stderr,
        )
        return attempt(command, env)[0]
    return code


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["--"]:
        args = args[1:]
    if not args:
        print("usage: oom-rerun <command> [args...]", file=sys.stderr)
        return 2
    try:
        code = run(args)
        return (
            128 - code if code < 0 else code
        )  # a signal death as the shell reports it (-9 -> 137)
    except OSError as error:
        print(f"oom-rerun: cannot run {args[0]}: {error.strerror}", file=sys.stderr)
        return 127


if __name__ == "__main__":
    sys.exit(main())
