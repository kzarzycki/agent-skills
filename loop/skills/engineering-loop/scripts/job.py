#!/usr/bin/env python3
"""Start, inspect, and stop an agent's long-lived jobs in their own session and process group.

Subcommands:
  start --record <file> [--lock <path>] [--log <file>] [--pid-file <file>]
        [--host-md <path>] [--inherit-stdio] [--on-exit <cmd>] -- <cmd...>
      Starts <cmd...> in a new session and process group under a detached guardian process,
      writes a JSON record (job_id, pid, pgid, pids, guardian_pid, guardian_pgid,
      guardian_start_id, leader_start_id, subreaper, command, lock, log, started_at, host,
      status, exit_code) to <file>, and holds an exclusive flock on <lock> in the guardian
      until every process in the group and any detached descendants have exited. On Linux,
      the guardian enables PR_SET_CHILD_SUBREAPER so even detached descendants that clear
      their environment and outlive their parent remain tracked; on macOS (no unprivileged
      subreaper), a descendant that leaves the process group, clears AGENT_JOB_ID, and
      outlives its parent cannot be tracked without root. Survives broken stdout/stderr pipes.
      Refuses commands matching a `Protected: <target>` line in ~/.agents/host.md
      (or AGENT_HOST_MD / --host-md).

  stop --record <file> [--pid <pid>] [--pgid <pgid>] [--timeout <seconds>] [--host-md <path>]
      Verifies ownership of the recorded process group / guardian before signaling (refusing
      stale records whose PGID or guardian PID was reused), signals only the recorded job's
      process group and tracked descendants (TERM, then KILL after --timeout), and waits until
      none remain and the guardian has released its lock. Refuses any pid/pgid not in the
      record, its own caller's process group, and any target matching a `Protected: <target>`
      line in ~/.agents/host.md.

  status --record <file>
      Prints a JSON summary of the recorded job's live state; exits 0 while running or
      waiting for its lock, 1 once exited, 2 if the record is missing or invalid.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import fcntl
import json
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

JOB_ID_ENV = "AGENT_JOB_ID"
HOST_MD_ENV = "AGENT_HOST_MD"
DEFAULT_HOST_MD = Path("~/.agents/host.md")
POLL_INTERVAL = 0.05
DEFAULT_STOP_TIMEOUT = 5.0
KILL_WAIT_SECONDS = 5.0
GUARDIAN_WAIT_SECONDS = 5.0
GUARDIAN_TERM_GRACE = 2.0

EXIT_OK = 0
EXIT_STOPPED_OR_ERROR = 1
EXIT_REFUSED = 2

PR_SET_CHILD_SUBREAPER = 36
TERMINAL_STATUSES = ("exited", "stopped")


@dataclass(frozen=True)
class ProcInfo:
    pid: int
    ppid: int
    pgid: int
    stat: str
    command: str


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def resolve_host_md(explicit: str | None = None) -> Path:
    raw = explicit or os.environ.get(HOST_MD_ENV)
    if raw:
        return Path(raw).expanduser()
    return DEFAULT_HOST_MD.expanduser()


def protected_targets(host_md: Path | None = None) -> list[str]:
    """Parse `Protected: <target>` lines from host.md (optional leading `-`/`*`/`+` bullet)."""
    path = host_md if host_md is not None else resolve_host_md()
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    targets: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith(("- ", "* ", "+ ")):
            line = line[2:].strip()
        match = re.match(r"(?i)^protected\s*:\s*(.+)$", line)
        if not match:
            continue
        value = re.sub(r"\s+#.*$", "", match.group(1)).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("`", "'", '"'):
            value = value[1:-1].strip()
        if value:
            targets.append(value)
    return targets


def _tokenize_command(command: Sequence[str] | str) -> list[str]:
    if not isinstance(command, str):
        return [str(w) for w in command if str(w)]
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def _shell_subtokens(token: str) -> list[str]:
    """Split a shell command string (e.g. from `sh -c "..."`) into tokens, preserving operators."""
    try:
        lex = shlex.shlex(token, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        return [t for t in lex if t]
    except ValueError:
        return token.split()


def _matches_word_sequence(seq: Sequence[str], words: Sequence[str]) -> bool:
    width = len(words)
    if width == 0 or len(seq) < width:
        return False
    target_list = list(words)
    return any(list(seq[idx : idx + width]) == target_list for idx in range(len(seq) - width + 1))


def matches_protected(command: Sequence[str] | str, targets: Sequence[str]) -> str | None:
    """Return the first protected target that matches `command`, or None."""
    if not targets:
        return None
    tokens = _tokenize_command(command)
    if not tokens:
        return None
    basenames = [os.path.basename(t) if "/" in t else t for t in tokens]
    sub_token_seqs: list[list[str]] = [tokens, basenames]
    for token in tokens:
        if any(ch in token for ch in (" ", "\t", "\n", ";", "|", "&", "(", ")", "`", "'", '"')):
            subs = _shell_subtokens(token)
            if subs:
                sub_token_seqs.append(subs)
                sub_token_seqs.append([os.path.basename(s) if "/" in s else s for s in subs])
    full_str = " ".join(tokens)
    start_sep = r"(?:^|[\s/;|&(`'\"=])"
    end_sep = r"(?:$|[\s/:;|&)`'\"])"
    for target in targets:
        words = target.split()
        if not words:
            continue
        if any(_matches_word_sequence(seq, words) for seq in sub_token_seqs):
            return target
        body = r"\s+".join(re.escape(w) for w in words)
        if re.search(f"{start_sep}{body}{end_sep}", full_str):
            return target
    return None


def enable_subreaper() -> bool:
    """Ask the Linux kernel to reparent orphaned descendants to this guardian process.

    On Linux, PR_SET_CHILD_SUBREAPER guarantees that even descendants that call setsid(),
    clear their environment, and outlive their parent are reparented to the guardian rather
    than PID 1. macOS has no unprivileged equivalent, so this returns False there.
    """
    if not sys.platform.startswith("linux"):
        return False
    try:
        import ctypes

        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        return libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) == 0
    except (OSError, AttributeError):
        return False


def _reap_children() -> None:
    """Non-blocking reap of any exited children (including reparented subreaper descendants)."""
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except OSError:
            return
        if pid <= 0:
            return


def process_start_id(pid: int) -> str | None:
    """Return a stable process start-time token for `pid` to detect PID/PGID reuse."""
    if pid <= 0:
        return None
    stat_path = Path(f"/proc/{pid}/stat")
    if stat_path.parent.is_dir():
        try:
            text = stat_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        rparen = text.rfind(")")
        if rparen != -1:
            fields = text[rparen + 1 :].split()
            # Field 3 (state) is fields[0], so field 22 (starttime in clock ticks) is fields[19].
            if len(fields) > 19:
                return f"proc:{fields[19]}"
        return None

    # macOS / BSD fallback: `ps -p <pid> -o lstart=` in C locale.
    try:
        res = subprocess.run(
            ["ps", "-p", str(pid), "-o", "lstart="],
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "LC_ALL": "C"},
        )
    except OSError:
        return None
    val = " ".join(res.stdout.split())
    if res.returncode == 0 and val:
        return f"lstart:{val}"
    return None


def list_processes() -> list[ProcInfo]:
    """List live non-zombie processes using POSIX/BSD `ps` (works on Linux and macOS)."""
    try:
        ps_proc = subprocess.Popen(
            ["ps", "-axo", "pid=,ppid=,pgid=,stat=,command="],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        stdout, _ = ps_proc.communicate()
    except OSError:
        return []
    ps_pid = ps_proc.pid
    procs: list[ProcInfo] = []
    for line in stdout.splitlines():
        parts = line.strip().split(None, 4)
        if len(parts) < 4:
            continue
        try:
            pid = int(parts[0])
            ppid = int(parts[1])
            pgid = int(parts[2])
        except ValueError:
            continue
        if pid == ps_pid:
            continue
        stat = parts[3]
        if stat.startswith("Z"):
            continue
        cmd = parts[4] if len(parts) > 4 else ""
        procs.append(ProcInfo(pid=pid, ppid=ppid, pgid=pgid, stat=stat, command=cmd))
    return procs


def pids_with_job_id(job_id: str) -> set[int]:
    """Find PIDs whose environment carries AGENT_JOB_ID=<job_id> on Linux (/proc) or macOS (ps eww)."""
    if not job_id:
        return set()
    needle_str = f"{JOB_ID_ENV}={job_id}"
    found: set[int] = set()
    proc_root = Path("/proc")
    if proc_root.is_dir():
        needle_bytes = needle_str.encode("utf-8")
        try:
            entries = list(proc_root.iterdir())
        except OSError:
            entries = []
        for entry in entries:
            if not entry.name.isdigit():
                continue
            try:
                data = (entry / "environ").read_bytes()
            except OSError:
                continue
            if needle_bytes in data.split(b"\x00"):
                found.add(int(entry.name))
        return found

    # macOS / BSD fallback: `ps eww` includes each process's environment for the current user.
    try:
        res = subprocess.run(
            ["ps", "eww", "-axo", "pid=,command="],
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
    except OSError:
        return set()
    token_re = re.compile(rf"(^|\s){re.escape(needle_str)}($|\s)")
    for line in res.stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 1)
        if len(parts) < 2 or not parts[0].isdigit():
            continue
        if token_re.search(parts[1]):
            found.add(int(parts[0]))
    return found


def is_guardian_owned(
    record: dict[str, Any], procs_by_pid: dict[int, ProcInfo] | None = None
) -> bool:
    """Return True iff `record["guardian_pid"]` is live and belongs to this job."""
    guardian_pid = record.get("guardian_pid")
    if not isinstance(guardian_pid, int) or guardian_pid <= 0:
        return False
    if guardian_pid == os.getpid():
        return True
    gproc = procs_by_pid.get(guardian_pid) if procs_by_pid is not None else None
    if procs_by_pid is not None:
        if gproc is None:
            return False
    elif not pid_alive(guardian_pid):
        return False

    recorded_start = record.get("guardian_start_id")
    if (
        isinstance(recorded_start, str)
        and recorded_start
        and process_start_id(guardian_pid) != recorded_start
    ):
        return False

    job_id = record.get("job_id")
    return not (
        isinstance(job_id, str)
        and job_id
        and gproc is not None
        and ("_guard" not in gproc.command or job_id not in gproc.command)
    )


def pgid_ownership_status(
    record: dict[str, Any],
    procs: list[ProcInfo],
    env_pids: set[int],
    excluded: set[int],
) -> str:
    """Classify `record["pgid"]` as `'absent'`, `'owned'`, or `'stale'` (reused PGID)."""
    rec_pgid = record.get("pgid")
    if not isinstance(rec_pgid, int) or rec_pgid <= 0:
        return "absent"
    in_pgid = [p for p in procs if p.pgid == rec_pgid and p.pid not in excluded]
    if not in_pgid:
        return "absent"

    if record.get("status") in TERMINAL_STATUSES:
        return "stale"

    by_pid = {p.pid: p for p in procs}
    rec_pid = record.get("pid")
    leader = next((p for p in in_pgid if p.pid == rec_pid), None)
    if leader is not None:
        recorded_start = record.get("leader_start_id")
        if isinstance(recorded_start, str) and recorded_start:
            return "owned" if process_start_id(leader.pid) == recorded_start else "stale"
        if leader.pid in env_pids or is_guardian_owned(record, by_pid):
            return "owned"
        return "stale"

    # Leader exited while other processes still exist in `rec_pgid`.
    if any(p.pid in env_pids for p in in_pgid) or is_guardian_owned(record, by_pid):
        return "owned"
    return "stale"


def inspect_job_processes(
    record: dict[str, Any], exclude_pids: set[int] | None = None
) -> tuple[list[ProcInfo], str, bool, dict[int, ProcInfo]]:
    """Return (matched_procs, pgid_status, guardian_owned, all_procs_by_pid)."""
    excluded = set(exclude_pids or ())
    excluded.add(os.getpid())
    guardian_pid = record.get("guardian_pid")
    if isinstance(guardian_pid, int):
        excluded.add(guardian_pid)

    procs = list_processes()
    by_pid = {p.pid: p for p in procs}
    children_of: dict[int, list[int]] = {}
    for p in procs:
        children_of.setdefault(p.ppid, []).append(p.pid)

    rec_pgid = record.get("pgid")
    job_id = record.get("job_id")
    env_pids = pids_with_job_id(job_id) if isinstance(job_id, str) and job_id else set()
    pgid_status = pgid_ownership_status(record, procs, env_pids, excluded)
    guardian_owned = is_guardian_owned(record, by_pid)

    matched: set[int] = set()
    for p in procs:
        if p.pid in excluded:
            continue
        if (
            pgid_status == "owned" and isinstance(rec_pgid, int) and p.pgid == rec_pgid
        ) or p.pid in env_pids:
            matched.add(p.pid)

    # On Linux (PR_SET_CHILD_SUBREAPER), orphaned descendants—even setsid + cleared env—
    # are reparented to the guardian, so walk from the owned guardian's children too.
    if (
        guardian_owned
        and isinstance(guardian_pid, int)
        and record.get("status") not in TERMINAL_STATUSES
    ):
        for child_pid in children_of.get(guardian_pid, ()):
            if child_pid not in excluded and child_pid in by_pid:
                matched.add(child_pid)

    # Transitively include descendants of any matched process (covers children that cleared env).
    frontier = list(matched)
    while frontier:
        curr = frontier.pop()
        for child_pid in children_of.get(curr, ()):
            if child_pid not in matched and child_pid not in excluded and child_pid in by_pid:
                matched.add(child_pid)
                frontier.append(child_pid)

    return (
        [by_pid[pid] for pid in sorted(matched) if pid in by_pid],
        pgid_status,
        guardian_owned,
        by_pid,
    )


def find_job_processes(
    record: dict[str, Any], exclude_pids: set[int] | None = None
) -> list[ProcInfo]:
    """Return all live non-zombie processes belonging to `record` (group, env, subreaper, descendants)."""
    matched, _, _, _ = inspect_job_processes(record, exclude_pids=exclude_pids)
    return matched


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def write_record(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
        os.replace(tmp_name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def read_record(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def safe_append_log(log_path: Path | None, line: str) -> None:
    if log_path is None:
        return
    with contextlib.suppress(OSError, BrokenPipeError):
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "ab", buffering=0) as handle:
            handle.write(line.encode("utf-8"))


def caller_protected_ids() -> tuple[set[int], set[int]]:
    """Return (protected_pids, protected_pgids) for the caller of `stop`."""
    pids = {os.getpid()}
    pgids = {os.getpgrp()}
    ppid = os.getppid()
    if ppid > 1:
        pids.add(ppid)
        with contextlib.suppress(OSError):
            pgids.add(os.getpgid(ppid))
    return pids, pgids


def normalize_exit_code(returncode: int) -> int:
    """Convert Python's negative signal returncode (-sig) to POSIX shell exit code (128 + sig)."""
    return 128 + abs(returncode) if returncode < 0 else returncode


def _stop_job_on_guardian_term(
    proc: subprocess.Popen[Any],
    record: dict[str, Any],
    guardian_pid: int,
    guardian_pgid: int,
    current_exit: int | None,
) -> int | None:
    """Stop the job's process group and tracked descendants when the guardian receives SIGTERM.

    Sends SIGTERM, waits up to GUARDIAN_TERM_GRACE (shorter than wait-for's KILL_GRACE so the
    guardian finishes killing and draining before wait-for escalates to SIGKILL), then escalates
    to SIGKILL and waits until every job process is gone before returning.
    """
    protected_pids = {guardian_pid}
    protected_pgids = {guardian_pgid}

    def _poll_and_inspect() -> tuple[int | None, list[ProcInfo], str]:
        nonlocal current_exit
        if current_exit is None:
            current_exit = proc.poll()
        if current_exit is not None:
            _reap_children()
        procs, pgid_status, _, _ = inspect_job_processes(record, exclude_pids={guardian_pid})
        return current_exit, procs, pgid_status

    current_exit, procs, pgid_status = _poll_and_inspect()
    if current_exit is None or procs:
        _signal_processes(
            procs,
            record,
            signal.SIGTERM,
            protected_pids,
            protected_pgids,
            pgid_owned=(pgid_status == "owned"),
        )
        if current_exit is None and not (pgid_status == "owned" and record.get("pgid") == proc.pid):
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.kill(proc.pid, signal.SIGTERM)
        term_deadline = time.monotonic() + GUARDIAN_TERM_GRACE
        while time.monotonic() < term_deadline:
            current_exit, procs, pgid_status = _poll_and_inspect()
            if current_exit is not None and not procs:
                return current_exit
            time.sleep(POLL_INTERVAL)

    while True:
        current_exit, procs, pgid_status = _poll_and_inspect()
        if current_exit is not None and not procs:
            return current_exit
        _signal_processes(
            procs,
            record,
            signal.SIGKILL,
            protected_pids,
            protected_pgids,
            pgid_owned=(pgid_status == "owned"),
        )
        if current_exit is None:
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.kill(proc.pid, signal.SIGKILL)
        time.sleep(POLL_INTERVAL)


def run_guardian(args: argparse.Namespace) -> int:
    """Internal detached guardian: holds lock until the job's entire group & descendants exit."""
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    term_requested = False

    def _on_term(_signum: int, _frame: Any) -> None:
        nonlocal term_requested
        term_requested = True

    # Keep SIGTERM on a Python handler (never SIG_IGN): POSIX exec resets caught handlers to
    # SIG_DFL in the started job, and a stall kill (SIGTERM to guardian) stops the job group.
    signal.signal(signal.SIGTERM, _on_term)

    record_path = Path(args.record)
    lock_path = Path(args.lock) if args.lock else None
    log_path = Path(args.log) if args.log else None
    pid_file = Path(args.pid_file) if args.pid_file else None
    ready_fd = args.ready_fd
    job_id = args.job_id
    cmd: list[str] = list(args.cmd)
    guardian_pid = os.getpid()
    guardian_pgid = os.getpgrp()
    guardian_start_id = process_start_id(guardian_pid)
    subreaper = enable_subreaper()
    host = socket.gethostname()
    started_at = utc_now()

    def signal_ready(msg: str = "ok\n") -> None:
        nonlocal ready_fd
        if ready_fd is not None:
            with contextlib.suppress(OSError):
                os.write(ready_fd, msg.encode("utf-8"))
            with contextlib.suppress(OSError):
                os.close(ready_fd)
            ready_fd = None

    lock_fd: int | None = None

    def release_lock() -> None:
        nonlocal lock_fd
        if lock_fd is not None:
            with contextlib.suppress(OSError):
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
            with contextlib.suppress(OSError):
                os.close(lock_fd)
            lock_fd = None

    def finish_stopped_before_spawn() -> int:
        write_record(
            record_path,
            {
                "job_id": job_id,
                "pid": None,
                "pgid": None,
                "pids": [],
                "guardian_pid": guardian_pid,
                "guardian_pgid": guardian_pgid,
                "guardian_start_id": guardian_start_id,
                "leader_start_id": None,
                "subreaper": subreaper,
                "command": cmd,
                "lock": str(lock_path) if lock_path else None,
                "log": str(log_path) if log_path else None,
                "started_at": started_at,
                "ended_at": utc_now(),
                "host": host,
                "status": "stopped",
                "exit_code": 143,
            },
        )
        signal_ready("ok\n")
        safe_append_log(log_path, "exit 143\n")
        release_lock()
        return 0

    if pid_file is not None:
        with contextlib.suppress(OSError):
            pid_file.parent.mkdir(parents=True, exist_ok=True)
            pid_file.write_text(f"{guardian_pid}\n", encoding="utf-8")

    safe_append_log(log_path, f"run {guardian_pid}\n")

    try:
        if lock_path is not None:
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o666)
            # Always write `lock <path>` before acquiring `--lock` so `wait-for` recognizes
            # locked gate runs (gate_stall) even when the lock is uncontended.
            safe_append_log(log_path, f"lock {lock_path}\n")
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                write_record(
                    record_path,
                    {
                        "job_id": job_id,
                        "pid": None,
                        "pgid": None,
                        "pids": [],
                        "guardian_pid": guardian_pid,
                        "guardian_pgid": guardian_pgid,
                        "guardian_start_id": guardian_start_id,
                        "leader_start_id": None,
                        "subreaper": subreaper,
                        "command": cmd,
                        "lock": str(lock_path),
                        "log": str(log_path) if log_path else None,
                        "started_at": started_at,
                        "host": host,
                        "status": "waiting_lock",
                        "exit_code": None,
                    },
                )
                signal_ready("waiting_lock\n")
                while not term_requested:
                    try:
                        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        time.sleep(POLL_INTERVAL)
                if term_requested:
                    return finish_stopped_before_spawn()

            with contextlib.suppress(OSError):
                os.ftruncate(lock_fd, 0)
                os.lseek(lock_fd, 0, os.SEEK_SET)
                os.write(lock_fd, f"{guardian_pid}\n".encode())
            safe_append_log(log_path, "locked\n")

        if term_requested:
            return finish_stopped_before_spawn()

        job_env = {**os.environ, JOB_ID_ENV: job_id}
        try:
            with contextlib.ExitStack() as stack:
                if log_path is not None:
                    log_path.parent.mkdir(parents=True, exist_ok=True)
                    log_handle = stack.enter_context(open(log_path, "ab", buffering=0))
                    stdout_target: Any = log_handle
                    stderr_target: Any = log_handle
                elif args.inherit_stdio:
                    stdout_target = None
                    stderr_target = None
                else:
                    stdout_target = subprocess.DEVNULL
                    stderr_target = subprocess.DEVNULL

                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=stdout_target,
                    stderr=stderr_target,
                    start_new_session=True,
                    close_fds=True,
                    env=job_env,
                )
        except OSError as exc:
            signal_ready(f"error: {exc}\n")
            return 1
        finally:
            if args.inherit_stdio:
                # Detach guardian's own stdio so a broken pipe never affects the guardian.
                with contextlib.suppress(OSError):
                    devnull_fd = os.open(os.devnull, os.O_RDWR)
                    try:
                        os.dup2(devnull_fd, 1)
                        os.dup2(devnull_fd, 2)
                    finally:
                        os.close(devnull_fd)

        leader_start_id = process_start_id(proc.pid)
        record: dict[str, Any] = {
            "job_id": job_id,
            "pid": proc.pid,
            "pgid": proc.pid,
            "pids": [proc.pid],
            "guardian_pid": guardian_pid,
            "guardian_pgid": guardian_pgid,
            "guardian_start_id": guardian_start_id,
            "leader_start_id": leader_start_id,
            "subreaper": subreaper,
            "command": cmd,
            "lock": str(lock_path) if lock_path else None,
            "log": str(log_path) if log_path else None,
            "started_at": started_at,
            "host": host,
            "status": "running",
            "exit_code": None,
        }
        write_record(record_path, record)
        signal_ready("ok\n")

        # Wait for the job leader and every tracked descendant, holding the lock until none remain.
        # If the guardian receives SIGTERM (e.g. from wait-for's stall kill), stop the job group
        # and wait until every job process is gone before releasing the lock.
        raw_exit_code: int | None = None
        stopped_by_guardian = False
        while True:
            if raw_exit_code is None:
                raw_exit_code = proc.poll()
            if term_requested:
                stopped_by_guardian = True
                raw_exit_code = _stop_job_on_guardian_term(
                    proc, record, guardian_pid, guardian_pgid, raw_exit_code
                )
                break
            if raw_exit_code is not None:
                _reap_children()
                if not find_job_processes(record, exclude_pids={guardian_pid}):
                    break
            time.sleep(POLL_INTERVAL)

        exit_code = normalize_exit_code(raw_exit_code if raw_exit_code is not None else 143)
        record["status"] = "stopped" if stopped_by_guardian else "exited"
        record["exit_code"] = exit_code
        record["ended_at"] = utc_now()
        write_record(record_path, record)
        safe_append_log(log_path, f"exit {exit_code}\n")

        # Release the lock as soon as the job group has completely drained and the terminal
        # record/log lines are written, before invoking --on-exit.
        release_lock()

        if args.on_exit and not stopped_by_guardian:
            with contextlib.suppress(OSError):
                subprocess.run(
                    args.on_exit,
                    shell=True,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
        return 0
    finally:
        signal_ready("error: guardian exited early\n")
        release_lock()


def cmd_start(args: argparse.Namespace) -> int:
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    cmd = list(args.cmd)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        print("start requires a command after --", file=sys.stderr)
        return EXIT_REFUSED

    host_md = resolve_host_md(args.host_md)
    targets = protected_targets(host_md)
    if hit := matches_protected(cmd, targets):
        print(
            f"refused: command matches protected target {hit!r} in {host_md}",
            file=sys.stderr,
        )
        return EXIT_REFUSED

    job_id = f"job-{uuid.uuid4().hex[:16]}"
    ready_r, ready_w = os.pipe()

    guardian_cmd = [
        sys.executable,
        os.path.abspath(__file__),
        "_guard",
        "--record",
        str(Path(args.record).resolve()),
        "--job-id",
        job_id,
        "--ready-fd",
        str(ready_w),
    ]
    if args.lock:
        guardian_cmd += ["--lock", str(Path(args.lock).resolve())]
    if args.log:
        guardian_cmd += ["--log", str(Path(args.log).resolve())]
    if args.pid_file:
        guardian_cmd += ["--pid-file", str(Path(args.pid_file).resolve())]
    if args.inherit_stdio:
        guardian_cmd += ["--inherit-stdio"]
    if args.on_exit:
        guardian_cmd += ["--on-exit", args.on_exit]
    guardian_cmd += ["--", *cmd]

    # Guardian must NOT carry AGENT_JOB_ID in its own environment.
    guardian_env = {k: v for k, v in os.environ.items() if k != JOB_ID_ENV}

    try:
        subprocess.Popen(
            guardian_cmd,
            stdin=subprocess.DEVNULL,
            stdout=None if args.inherit_stdio else subprocess.DEVNULL,
            stderr=None if args.inherit_stdio else subprocess.DEVNULL,
            start_new_session=True,
            pass_fds=(ready_w,),
            env=guardian_env,
        )
    except OSError as exc:
        os.close(ready_r)
        os.close(ready_w)
        print(f"failed to start guardian: {exc}", file=sys.stderr)
        return EXIT_STOPPED_OR_ERROR

    os.close(ready_w)
    chunks: list[bytes] = []
    try:
        while True:
            chunk = os.read(ready_r, 4096)
            if not chunk:
                break
            chunks.append(chunk)
    finally:
        os.close(ready_r)

    status_line = b"".join(chunks).decode("utf-8", errors="replace").strip()
    if status_line.startswith("error:"):
        print(status_line, file=sys.stderr)
        return EXIT_STOPPED_OR_ERROR

    record = read_record(Path(args.record))
    if record is None:
        print(f"guardian did not write record {args.record}", file=sys.stderr)
        return EXIT_STOPPED_OR_ERROR

    with contextlib.suppress(BrokenPipeError, OSError):
        print(json.dumps(record))
        sys.stdout.flush()
    return EXIT_OK


def _signal_processes(
    procs: list[ProcInfo],
    record: dict[str, Any],
    sig: int,
    protected_pids: set[int],
    protected_pgids: set[int],
    *,
    pgid_owned: bool,
) -> None:
    guardian_pid = record.get("guardian_pid")
    guardian_pgid = record.get("guardian_pgid")
    rec_pgid = record.get("pgid")

    if (
        pgid_owned
        and isinstance(rec_pgid, int)
        and rec_pgid > 0
        and rec_pgid not in protected_pgids
        and rec_pgid != guardian_pgid
    ):
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            os.killpg(rec_pgid, sig)

    for proc in procs:
        if proc.pid in protected_pids or proc.pid == guardian_pid:
            continue
        if proc.pgid in protected_pgids or proc.pgid == guardian_pgid:
            continue
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            os.kill(proc.pid, sig)


def cmd_stop(args: argparse.Namespace) -> int:
    record_path = Path(args.record)
    record = read_record(record_path)
    if record is None:
        print(f"refused: missing or invalid record {record_path}", file=sys.stderr)
        return EXIT_REFUSED

    job_id = record.get("job_id")
    command = record.get("command")
    guardian_pid = record.get("guardian_pid")
    if not isinstance(job_id, str) or not job_id or not isinstance(command, list):
        print(f"refused: incomplete record {record_path}", file=sys.stderr)
        return EXIT_REFUSED

    host_md = resolve_host_md(args.host_md)
    targets = protected_targets(host_md)
    if hit := matches_protected(command, targets):
        print(
            f"refused: recorded command matches protected target {hit!r} in {host_md}",
            file=sys.stderr,
        )
        return EXIT_REFUSED

    protected_pids, protected_pgids = caller_protected_ids()

    def _validate_live_state(
        rec: dict[str, Any], live_procs: list[ProcInfo], live_pgid_status: str
    ) -> int | None:
        r_pid = rec.get("pid")
        r_pgid = rec.get("pgid")
        if (isinstance(r_pgid, int) and r_pgid in protected_pgids) or (
            isinstance(r_pid, int) and r_pid in protected_pids
        ):
            print("refused: recorded target belongs to caller's process group", file=sys.stderr)
            return EXIT_REFUSED

        if live_pgid_status == "stale":
            print(
                f"refused: stale record {record_path}; pgid {r_pgid} is no longer owned by this job",
                file=sys.stderr,
            )
            return EXIT_REFUSED

        if args.pid is not None:
            recorded_pids = {p for p in rec.get("pids", []) if isinstance(p, int)}
            if isinstance(r_pid, int):
                recorded_pids.add(r_pid)
            live_pids = {p.pid for p in live_procs}
            if args.pid not in recorded_pids and args.pid not in live_pids:
                print(f"refused: pid {args.pid} is not in record {record_path}", file=sys.stderr)
                return EXIT_REFUSED
            if args.pid in protected_pids:
                print("refused: target pid belongs to caller", file=sys.stderr)
                return EXIT_REFUSED

        if args.pgid is not None:
            live_pgids = {p.pgid for p in live_procs}
            if args.pgid != r_pgid and args.pgid not in live_pgids:
                print(f"refused: pgid {args.pgid} is not in record {record_path}", file=sys.stderr)
                return EXIT_REFUSED
            if args.pgid in protected_pgids:
                print("refused: target pgid belongs to caller's process group", file=sys.stderr)
                return EXIT_REFUSED

        # Check every live process belonging to the job against host.md and caller's group before signaling.
        for proc in live_procs:
            if hit := matches_protected(proc.command, targets):
                print(
                    f"refused: live pid {proc.pid} matches protected target {hit!r} in {host_md}",
                    file=sys.stderr,
                )
                return EXIT_REFUSED
            if proc.pgid in protected_pgids or proc.pid in protected_pids:
                print(
                    f"refused: live pid {proc.pid} belongs to caller's process group",
                    file=sys.stderr,
                )
                return EXIT_REFUSED
        return None

    procs, pgid_status, guardian_owned, by_pid = inspect_job_processes(record)
    if (err := _validate_live_state(record, procs, pgid_status)) is not None:
        return err

    rec_pid = record.get("pid")

    # Handle a job queued on its lock (no child recorded yet), including the race where it
    # transitions from waiting_lock to running while stop is invoked.
    if rec_pid is None and isinstance(guardian_pid, int) and guardian_pid > 0:
        if guardian_pid in by_pid:
            if not guardian_owned:
                print(
                    f"refused: stale record {record_path}; guardian pid {guardian_pid} is no longer owned by this job",
                    file=sys.stderr,
                )
                return EXIT_REFUSED
            if record.get("status") in TERMINAL_STATUSES and not procs:
                return EXIT_OK
            guardian_pgid = record.get("guardian_pgid")
            if guardian_pgid in protected_pgids or guardian_pid in protected_pids:
                print("refused: guardian belongs to caller's process group", file=sys.stderr)
                return EXIT_REFUSED
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.kill(guardian_pid, signal.SIGTERM)
            if not procs:
                wait_budget = max(args.timeout, min(1.0, GUARDIAN_WAIT_SECONDS))
                deadline = time.monotonic() + wait_budget
                while time.monotonic() < deadline:
                    latest = read_record(record_path)
                    if (
                        latest is not None
                        and latest.get("job_id") == job_id
                        and isinstance(latest.get("pid"), int)
                    ):
                        record = latest
                        break
                    procs, pgid_status, guardian_owned, by_pid = inspect_job_processes(record)
                    if procs:
                        break
                    if not guardian_owned:
                        return EXIT_OK
                    time.sleep(POLL_INTERVAL)
                else:
                    latest = read_record(record_path)
                    if (
                        latest is not None
                        and latest.get("job_id") == job_id
                        and isinstance(latest.get("pid"), int)
                    ):
                        record = latest
                    else:
                        procs, pgid_status, guardian_owned, by_pid = inspect_job_processes(record)
                        if not procs and not guardian_owned:
                            return EXIT_OK
                        if not procs and guardian_owned:
                            print(
                                f"guardian pid {guardian_pid} is still alive after timeout",
                                file=sys.stderr,
                            )
                            return EXIT_STOPPED_OR_ERROR
            # Re-inspect and re-validate before falling through to stop the transitioned job.
            procs, pgid_status, guardian_owned, by_pid = inspect_job_processes(record)
            if (err := _validate_live_state(record, procs, pgid_status)) is not None:
                return err
        elif not procs:
            return EXIT_OK

    if procs:
        _signal_processes(
            procs,
            record,
            signal.SIGTERM,
            protected_pids,
            protected_pgids,
            pgid_owned=(pgid_status == "owned"),
        )
        deadline = time.monotonic() + max(args.timeout, 0.0)
        while time.monotonic() < deadline:
            remaining, rem_pgid_status, _, _ = inspect_job_processes(record)
            if not remaining:
                break
            time.sleep(POLL_INTERVAL)

        remaining, rem_pgid_status, _, _ = inspect_job_processes(record)
        if remaining:
            _signal_processes(
                remaining,
                record,
                signal.SIGKILL,
                protected_pids,
                protected_pgids,
                pgid_owned=(rem_pgid_status == "owned"),
            )
            kill_deadline = time.monotonic() + KILL_WAIT_SECONDS
            while time.monotonic() < kill_deadline:
                remaining, rem_pgid_status, _, _ = inspect_job_processes(record)
                if not remaining:
                    break
                _signal_processes(
                    remaining,
                    record,
                    signal.SIGKILL,
                    protected_pids,
                    protected_pgids,
                    pgid_owned=(rem_pgid_status == "owned"),
                )
                time.sleep(POLL_INTERVAL)
            if remaining:
                still = ", ".join(str(p.pid) for p in remaining)
                print(f"job processes still alive after SIGKILL: {still}", file=sys.stderr)
                return EXIT_STOPPED_OR_ERROR

    # Wait for the owned guardian to finish draining, updating the record, and releasing the lock.
    if guardian_owned and isinstance(guardian_pid, int) and guardian_pid > 0:
        g_deadline = time.monotonic() + GUARDIAN_WAIT_SECONDS
        while is_guardian_owned(record) and time.monotonic() < g_deadline:
            time.sleep(POLL_INTERVAL)
        if is_guardian_owned(record):
            print(
                f"guardian pid {guardian_pid} is still alive after {GUARDIAN_WAIT_SECONDS}s",
                file=sys.stderr,
            )
            return EXIT_STOPPED_OR_ERROR

    # Final check: never return 0 while a job process is still alive.
    leftover, _, _, _ = inspect_job_processes(record)
    if leftover:
        still = ", ".join(str(p.pid) for p in leftover)
        print(f"job processes still alive after stop: {still}", file=sys.stderr)
        return EXIT_STOPPED_OR_ERROR

    return EXIT_OK


def cmd_status(args: argparse.Namespace) -> int:
    record_path = Path(args.record)
    record = read_record(record_path)
    if record is None:
        print(f"missing or invalid record: {record_path}", file=sys.stderr)
        return EXIT_REFUSED

    procs, _, guardian_alive, _ = inspect_job_processes(record)
    guardian_pid = record.get("guardian_pid")
    waiting_lock = record.get("status") == "waiting_lock" and guardian_alive

    if waiting_lock:
        state = "waiting_lock"
    elif procs:
        state = "running"
    elif guardian_alive:
        state = "draining"
    else:
        state = record.get("status") or "exited"
        if state == "running":
            state = "exited"

    summary = {
        "status": state,
        "job_id": record.get("job_id"),
        "pid": record.get("pid"),
        "pgid": record.get("pgid"),
        "alive_pids": [p.pid for p in procs],
        "guardian_pid": guardian_pid,
        "guardian_alive": guardian_alive,
        "command": record.get("command"),
        "lock": record.get("lock"),
        "log": record.get("log"),
        "started_at": record.get("started_at"),
        "host": record.get("host"),
        "exit_code": record.get("exit_code"),
    }
    print(json.dumps(summary))
    return EXIT_OK if state in ("running", "waiting_lock", "draining") else EXIT_STOPPED_OR_ERROR


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="job.py",
        description="Start, inspect, and stop an agent's long-lived jobs.",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_start = sub.add_parser("start", help="Start a long-lived job in its own session and group.")
    p_start.add_argument("--record", required=True, help="Path to the JSON job record file.")
    p_start.add_argument("--lock", help="Optional lock file path held until the group exits.")
    p_start.add_argument(
        "--log", help="Optional log file for job stdout/stderr and lifecycle lines."
    )
    p_start.add_argument("--pid-file", help="Optional file to write the guardian PID into.")
    p_start.add_argument("--host-md", help="Override path to host.md (default ~/.agents/host.md).")
    p_start.add_argument(
        "--inherit-stdio",
        action="store_true",
        help="Let the job inherit stdout/stderr instead of redirecting to /dev/null (when --log is unset).",
    )
    p_start.add_argument("--on-exit", help="Optional shell command run by the guardian after exit.")
    p_start.add_argument("cmd", nargs=argparse.REMAINDER, help="Command to run (after --).")

    p_stop = sub.add_parser("stop", help="Stop a recorded job and wait until all processes exit.")
    p_stop.add_argument("--record", required=True, help="Path to the JSON job record file.")
    p_stop.add_argument("--pid", type=int, help="Verify this PID is in the record before stopping.")
    p_stop.add_argument(
        "--pgid", type=int, help="Verify this PGID is in the record before stopping."
    )
    p_stop.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_STOP_TIMEOUT,
        help=f"Seconds to wait after SIGTERM before SIGKILL (default {DEFAULT_STOP_TIMEOUT}).",
    )
    p_stop.add_argument("--host-md", help="Override path to host.md (default ~/.agents/host.md).")

    p_status = sub.add_parser("status", help="Inspect a recorded job's live state.")
    p_status.add_argument("--record", required=True, help="Path to the JSON job record file.")

    p_guard = sub.add_parser("_guard", help=argparse.SUPPRESS)
    p_guard.add_argument("--record", required=True)
    p_guard.add_argument("--job-id", required=True)
    p_guard.add_argument("--ready-fd", type=int, required=True)
    p_guard.add_argument("--lock")
    p_guard.add_argument("--log")
    p_guard.add_argument("--pid-file")
    p_guard.add_argument("--inherit-stdio", action="store_true")
    p_guard.add_argument("--on-exit")
    p_guard.add_argument("cmd", nargs=argparse.REMAINDER)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.subcommand == "start":
        return cmd_start(args)
    if args.subcommand == "stop":
        return cmd_stop(args)
    if args.subcommand == "status":
        return cmd_status(args)
    if args.subcommand == "_guard":
        if args.cmd and args.cmd[0] == "--":
            args.cmd = args.cmd[1:]
        return run_guardian(args)
    return EXIT_STOPPED_OR_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
