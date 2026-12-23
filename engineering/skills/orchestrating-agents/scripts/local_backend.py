#!/usr/bin/env python3
"""The local backend: run another vendor's CLI as a tracked process, brief file in, report file out.

    python3 local_backend.py start <claude|codex> <brief> <report> [--model M] [--workspace DIR]
    python3 local_backend.py wait <id> [--timeout S]    # 0 report, 1 failed, 3 question, 4 still running
    python3 local_backend.py list
    python3 local_backend.py close <id>

The CLI's stdin is the brief, which names the report path; the CLI writes it, or `<report>.question`. The harness is
taken as given and checked against `harnesses:` (the omnigent-agents skill's loop_config.py) right before the launch.
The process is the gatekeeper skill's job.py's to start, inspect and stop; each agent's record and log are under
`~/.agents/local-agents/<id>/`. Permissions and their limits: backends/native.md. agy is not offered: it isn't proven
here.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

from _installed import installed

STATE = Path(".agents") / "local-agents"
QUESTION = ".question"
WAIT_LIMIT = 570.0
POLL = 0.2
EXIT_FAILED, EXIT_QUESTION, EXIT_RUNNING = 1, 3, 4
# the lead's own markers: inherited, they would name the child's invoker wrongly
LEAD_MARKERS = ("CLAUDECODE", "CODEX_THREAD_ID")
CLAUDE_SETTINGS = {
    "sandbox": {
        "enabled": True,
        "failIfUnavailable": True,  # else Claude Code runs the commands unsandboxed
        "autoAllowBashIfSandboxed": True,  # nobody is there to approve a test run
        "allowUnsandboxedCommands": False,
    }
}


class Refused(Exception):
    pass


def launch_command(harness: str, model: str = "", add_dir: str = "") -> tuple[list[str], str]:
    """``harness``'s command line, which reads the brief on stdin, and the permission mode it runs in, set by flags so
    the developer's own defaults don't decide it. ``add_dir``: a directory outside the workspace to write to."""
    if harness == "claude":
        cmd = ["claude", "-p", "--permission-mode", "acceptEdits", "--permission-prompts", "none"]
        cmd += ["--settings", json.dumps(CLAUDE_SETTINGS), "--output-format", "text"]
        cmd += ["--add-dir", add_dir] if add_dir else []
        cmd += ["--model", model] if model else []
        mode = "acceptEdits, no permission prompts, Bash only inside the sandbox"
    elif harness == "codex":
        cmd = ["codex", "exec", "--sandbox", "workspace-write", "--ignore-rules"]
        cmd += ["-c", "approval_policy=never"]
        cmd += ["-c", "sandbox_workspace_write.network_access=false"]
        cmd += ["--add-dir", add_dir] if add_dir else []
        cmd += ["-m", model] if model else []
        cmd += ["-"]
        mode = "sandbox workspace-write, approval never, network off"
    else:
        raise Refused(f"the local backend starts claude or codex, not {harness}")
    return cmd, mode


def loop_config():
    """The omnigent-agents skill's ``loop_config.py``, the one reader of ``harnesses:``, loaded by path."""
    path = installed("omnigent-agents") / "loop_config.py"
    spec = importlib.util.spec_from_file_location("local_backend_loop_config", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def refuse_unlisted(harness: str, root: Path) -> None:
    reader = loop_config()
    try:
        config = reader.load_config(root)
    except reader.ConfigError as e:
        raise Refused(f"loop config: {e}") from None
    if why := reader.harness_refusal(config, harness):
        raise Refused(why)


def job(*args: str, **kw: object) -> subprocess.CompletedProcess:
    """The gatekeeper skill's ``job.py`` with ``args``."""
    cmd = [sys.executable, str(installed("gatekeeper") / "job.py"), *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=False, **kw)  # type: ignore[call-overload]


def agent_dir(agent: str) -> Path:
    return Path.home() / STATE / agent


def load(agent: str) -> dict:
    try:
        return json.loads((agent_dir(agent) / "agent.json").read_text())
    except (OSError, ValueError):
        raise Refused(f"no local agent {agent}: see `list`") from None


def start(harness: str, brief: str, report: str, model: str = "", workspace: str = ".") -> None:
    top = subprocess.run(
        ["git", "-C", workspace, "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    if top.returncode:
        raise Refused(f"{workspace} is not inside a git checkout")
    root = Path(top.stdout.strip())
    briefed, out = Path(brief).resolve(), Path(report).resolve()
    if not briefed.is_file():
        raise Refused(f"no brief at {briefed}")
    for old in (out, Path(f"{out}{QUESTION}")):
        if old.exists():
            raise Refused(f"{old} is already there, so it would read as this agent's: move it")
    outside = "" if out.parent.is_relative_to(root) else str(out.parent)
    command, mode = launch_command(harness, model, outside)
    agent = f"{harness}-{out.stem}-{uuid.uuid4().hex[:6]}"
    folder = agent_dir(agent)
    record, log = folder / "job.json", folder / "log"
    refuse_unlisted(harness, root)
    out.parent.mkdir(parents=True, exist_ok=True)
    folder.mkdir(parents=True)
    # job.py gives the process no stdin, so sh opens the brief on it
    wrapped = ["sh", "-c", 'exec "$@" < "$0"', str(briefed), *command]
    env = {k: v for k, v in os.environ.items() if k not in LEAD_MARKERS}
    done = job(
        "start", "--record", str(record), "--log", str(log), "--", *wrapped, cwd=str(root), env=env
    )
    if done.returncode:
        raise Refused(f"{harness} did not start: {done.stderr.strip()}")
    meta = {"harness": harness, "report": str(out), "workspace": str(root), "mode": mode}
    (folder / "agent.json").write_text(json.dumps(meta) + "\n")
    print(f"id {agent}\nmode {mode}\nlog {log}")


def running(agent: str) -> bool:
    done = job("status", "--record", str(agent_dir(agent) / "job.json"))
    if done.returncode not in (0, 1):
        raise Refused(f"{agent}: {done.stderr.strip()}")
    return done.returncode == 0


def written(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def wait(agent: str, timeout: float = WAIT_LIMIT) -> int:
    report = Path(load(agent)["report"])
    end = time.monotonic() + timeout
    while running(agent):
        if time.monotonic() >= end:
            print(f"still running: {agent}")
            return EXIT_RUNNING
        time.sleep(POLL)
    code = json.loads((agent_dir(agent) / "job.json").read_text()).get("exit_code")
    question = Path(f"{report}{QUESTION}")
    if written(question):
        print(f"question {question}")
        return EXIT_QUESTION
    if written(report):
        print(f"report {report} (CLI exit {code})")
        return 0
    print(
        f"failed: {agent} exited {code} without writing {report}; see {agent_dir(agent) / 'log'}",
        file=sys.stderr,
    )
    return EXIT_FAILED


def listing() -> None:
    for meta in sorted((Path.home() / STATE).glob("*/agent.json")):
        agent = meta.parent.name
        found = load(agent)
        state = "running" if running(agent) else "ended"
        print(f"{agent} {state} {found['harness']} {found['workspace']} {found['report']}")


def close(agent: str, timeout: float = 5.0) -> None:
    load(agent)
    folder = agent_dir(agent)
    done = job("stop", "--record", str(folder / "job.json"), "--timeout", str(timeout))
    if done.returncode:
        raise Refused(f"{agent} was not stopped: {done.stderr.strip()}")
    (folder / "agent.json").unlink()
    print(f"closed {agent}; log {folder / 'log'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start", help="start a CLI on a brief")
    s.add_argument("harness", choices=("claude", "codex"), help="agy isn't proven here")
    s.add_argument("brief")
    s.add_argument("report")
    s.add_argument("--model", default="")
    s.add_argument("--workspace", default=".", help="the checkout the agent works in")
    w = sub.add_parser("wait", help="wait for an agent's report")
    w.add_argument("id")
    w.add_argument("--timeout", type=float, default=WAIT_LIMIT)
    sub.add_parser("list", help="the agents not yet closed")
    c = sub.add_parser("close", help="stop an agent and everything it started")
    c.add_argument("id")
    c.add_argument("--timeout", type=float, default=5.0, help="seconds between SIGTERM and SIGKILL")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "start":
            start(args.harness, args.brief, args.report, args.model, args.workspace)
        elif args.cmd == "wait":
            return wait(args.id, args.timeout)
        elif args.cmd == "list":
            listing()
        else:
            close(args.id, args.timeout)
    except (Refused, OSError) as e:
        print(f"local backend: {e}", file=sys.stderr)
        return EXIT_FAILED
    return 0


if __name__ == "__main__":
    sys.exit(main())
