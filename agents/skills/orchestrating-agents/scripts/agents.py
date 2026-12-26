#!/usr/bin/env python3
"""Start, wait for, message, list and close agents with one command, whichever backend runs them (#5011).

    python3 agents.py start --role R [--pr N] [--harness H] [--model M] [--effort E] [--author SIG] [--title T]
                            [--workspace DIR] <brief> <report>
    python3 agents.py wait <id> [--timeout S]      # 0 report, 1 failed, 3 question, 4 still running (local)
    python3 agents.py message <id> <file or text>  # the same conversation goes on, for a new report
    python3 agents.py list
    python3 agents.py close <id>

The backend is the loop config's `backend:`, else the one this session runs in (`$OMNIGENT`, `$HERDR_ENV`), else local.
choice.py chooses the harness, model and effort, the same on both; the brief written beside the report is the same too.
On Omnigent the agent is a session (the `omnigent-agents` skill's driver). Locally another vendor's harness is a tracked
process (local_backend.py), and your own is a native subagent, which only you can start: `start` prints its brief and
model and starts nothing. ../SKILL.md says when to use which command."""

from __future__ import annotations

import argparse
import contextlib
import functools
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import choice
import local_backend
from _installed import installed

LOOP_CONFIG = choice.LOOP_CONFIG
Fail = choice.Fail
SESSIONS = (
    Path(".agents") / "omnigent-agents"
)  # each Omnigent session started here: its report and harness
NATIVE = "a native subagent is your own harness's: wait for it, message it and close it with that harness's tools"


def beside(report: Path, suffix: str) -> Path:
    return report.with_name(report.name + suffix)


class Local:
    """This machine, with no server: a native subagent of the harness in use, else a vendor's CLI as a process."""

    name = "local"
    sessions = False  # no server, so no cloud session

    def __init__(self, own: str) -> None:
        self.own = own

    def probe(self, pools: Sequence[Any]) -> Callable[[str], str]:
        idents = {pool.name: pool.harness_id for pool in pools}

        def why_not(name: str) -> str:
            harness = choice.login_of(idents.get(name, name))
            if harness == self.own:
                return ""
            if harness not in ("claude", "codex"):
                return "the local backend runs claude and codex"
            return "" if shutil.which(harness) else f"no {harness} CLI on this machine"

        return why_not

    def counts(self, pools: Sequence[Any]) -> Mapping[str, int]:
        return {}

    def start(
        self, picked: Any, role: str, brief: Path, report: Path, args: Any, root: Path
    ) -> None:
        if picked.mode == "cloud":
            print(f"{picked.name}: no cloud session without Omnigent; {picked.harness} runs here")
        if why := self.probe([picked.pool] if picked.pool else [])(picked.name):  # a flag's harness
            raise Fail(f"--harness {picked.name}: {why}")
        if picked.harness == self.own:
            print(
                "native subagent: start one with your harness's own tool, on this brief and model\n"
                f"brief {brief}\nmodel {picked.model or 'the harness default'}"
            )
            return
        local_backend.start(
            picked.harness,
            str(brief),
            str(report),
            picked.model or "",
            str(root),
            picked.effort or "",
        )


@functools.cache
def driver() -> Any:
    """The `omnigent-agents` skill's omnigent_agent.py as a module; the process exits naming the skill where it isn't
    installed."""
    path = installed("omnigent-agents") / "omnigent_agent.py"
    spec = importlib.util.spec_from_file_location("agents_omnigent", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OmnigentSessions:
    """Sessions of an Omnigent server, through the `omnigent-agents` skill's driver, which chooses nothing here."""

    name = "omnigent"
    sessions = True

    def __init__(self) -> None:
        self.driver = driver()
        self._server: Any = None

    @property
    def server(self) -> Any:
        self._server = self._server or self.driver.Omnigent()
        return self._server

    def probe(self, pools: Sequence[Any]) -> Callable[[str], str]:
        return self.driver.start_probe(self.server, pools, None)

    def counts(self, pools: Sequence[Any]) -> Mapping[str, int]:
        return self.driver.active_cloud_counts(self.server, pools)

    def run(self, *argv: str) -> int:
        return int(self.driver.main([str(word) for word in argv]))

    def start(
        self, picked: Any, role: str, brief: Path, report: Path, args: Any, root: Path
    ) -> None:
        kind = Path(role).stem
        words = ["start", "auto", args.title or f"{kind} {report.stem}", brief, report]
        words += ["--harness", picked.name, "--chosen", picked.record, "--workspace", root]
        words += ["--role", role] if Path(role).is_file() else []
        words += ["--top-level"] if kind == "lead" else []
        words += ["--model", picked.model] if picked.model else []
        words += ["--effort", picked.effort] if picked.effort else []
        words += ["--author", args.author] if args.author else []
        # a host worker's PR is its brief's to name: the driver's --pr has a session report on the PR
        on_pr = args.pr and (kind == "verifier" or picked.mode == "cloud")
        words += ["--pr", args.pr] if on_pr else []
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            code = self.run(*words)
        sid = next(iter(said.getvalue().splitlines()), "")
        if code or not sid:
            if self.driver.launcher_failed(report):  # its note of the failure is no agent's report
                report.unlink()
            raise Fail(f"the session did not start (exit {code})")
        found = {
            "report": str(report),
            "workspace": str(root),
            "harness": picked.pool.harness_id if picked.pool else picked.name,
            "verdict": kind == "verifier",
            "pr": args.pr if on_pr and picked.mode == "cloud" else None,
        }
        path = Path.home() / SESSIONS / f"{sid}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(found) + "\n")
        print(f"id {sid}")


def session_record(agent: str) -> dict[str, Any] | None:
    """What ``start`` kept of the Omnigent session ``agent``, None where it started none of that id."""
    if Path(agent).name != agent:
        return None
    return local_backend.read_json(
        Path.home() / SESSIONS / f"{agent}.json", ("report", "workspace", "harness")
    )


def checkout(workspace: str) -> Path:
    root = choice.checkout_root(workspace)
    if not root:
        raise Fail(f"{workspace} is not inside a git checkout")
    return Path(root)


def load(root: Path | None) -> Any:
    try:
        return LOOP_CONFIG.load_config(root)
    except LOOP_CONFIG.ConfigError as e:
        raise Fail(f"loop config: {e}") from None


def backend_name(config: Any) -> str:
    """The loop config's `backend:`, else the one this session's environment names, else `local`."""
    named, _ = config.value("backend")
    if not named and os.environ.get("OMNIGENT") == "1":
        named = "omnigent"
    if not named and os.environ.get("HERDR_ENV") == "1":
        named = "herdr-link"
    if named == "herdr-link":
        raise Fail(
            "backend herdr-link: start, message and close agents as backends/herdr-link.md says"
        )
    return "omnigent" if named == "omnigent" else "local"


def write_brief(role: str, brief: str, report: Path) -> Path:
    """The brief as every backend hands it over: the role line, where the report and a question go, the specifics."""
    line = choice.role_sentence(role) if Path(role).is_file() else ""
    path = beside(report, ".agent-brief.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"This file is your brief.\n{line}"
        f"Write your final report to {report}, once, when done: keep any progress notes in another file, since the"
        " report path is read as your answer.\n"
        "Never address the owner. If you need a decision the brief, the spec and the repo do not settle, write the"
        f" question to {beside(report, local_backend.QUESTION)}, reply with only that path, and stop: the answer comes"
        " as your next message.\n"
        "When done, reply with only the report path.\n\n" + brief
    )
    return path


def start(args: argparse.Namespace) -> int:
    root = checkout(args.workspace)
    config = load(root)
    text = choice.text_or_file(args.brief)[0]
    role = str(choice.resolve_role(args.role))
    kind = Path(role).stem
    if not Path(role).is_file() and role not in LOOP_CONFIG.ROLES:
        raise Fail(f"--role {args.role}: no role file, nor one of {', '.join(LOOP_CONFIG.ROLES)}")
    report = Path(args.report).resolve()
    for old in (report, beside(report, local_backend.QUESTION)):
        if old.exists():
            raise Fail(f"{old} is already there, so it would read as this agent's: move it")
    backend: Any = (
        OmnigentSessions()
        if backend_name(config) == "omnigent"
        else Local(LOOP_CONFIG.invoking_harness())
    )
    pools = choice.configured_cloud_pools(config)
    picked = choice.choose(
        config,
        kind,
        lambda: choice.job_attributes(kind, text, str(root), True, args.pr),
        {"harness": args.harness, "model": args.model, "effort": args.effort},
        backend.probe(pools),
        author=args.author,
        policy=choice.policy_of(root),
        counts=backend.counts,
        sessions=backend.sessions,
    )
    print(
        f"backend {backend.name}\nharness {picked.harness}{' cloud' if picked.mode else ''} (from {picked.source}),"
        f" model {picked.model or 'the harness default'}, effort {picked.effort or 'the harness default'}"
        + ("; same family as the author" if picked.same_family else "")
        + (f"\n{picked.note}" if picked.note else "")
        + (f"\n{picked.record}" if picked.record else "")
    )
    brief = write_brief(role, text, report)
    backend.start(picked, role, brief, report, args, root)
    if picked.record:  # the merge gate reads it beside the report (`record verdict`)
        beside(report, ".harnesses").write_text(picked.record + "\n")
    return 0


def holder(agent: str) -> tuple[str, dict[str, Any]]:
    """The backend that holds ``agent`` and what ``start`` kept of it."""
    if (found := session_record(agent)) is not None:
        return "omnigent", found
    if Path(agent).name == agent and (local_backend.agent_dir(agent) / "agent.json").is_file():
        return "local", {}
    raise Fail(f"no agent {agent} was started here (`list` shows them); {NATIVE}")


def wait(args: argparse.Namespace) -> int:
    where, found = holder(args.id)
    if where == "local":
        limit = local_backend.WAIT_LIMIT if args.timeout is None else args.timeout
        return local_backend.wait(args.id, limit)
    words = ["wait", args.id, found["report"]]
    words += ["--verdict"] if found.get("verdict") else []
    words += ["--pr", found["pr"]] if found.get("pr") else []
    words += ["--timeout", args.timeout] if args.timeout is not None else []
    return OmnigentSessions().run(*words)


def message(args: argparse.Namespace) -> int:
    where, found = holder(args.id)
    text = choice.text_or_file(args.text)[0]
    if where == "local":
        local_backend.message(args.id, text)
        return 0
    # the session's harness is sent this too, so the list as it is now decides
    if why := LOOP_CONFIG.harness_refusal(load(Path(found["workspace"])), found["harness"]):
        raise Fail(why)
    words = ["send", args.id, args.text, found["report"], "--unarchive"]
    words += ["--pr", found["pr"]] if found.get("pr") else []
    return OmnigentSessions().run(*words)


def listing(_args: argparse.Namespace) -> int:
    local_backend.listing()
    started = sorted(path.stem for path in (Path.home() / SESSIONS).glob("*.json"))
    return OmnigentSessions().run("status", *started) if started else 0


def close(args: argparse.Namespace) -> int:
    where, _ = holder(args.id)
    if where == "local":
        local_backend.close(args.id)
        return 0
    sessions = OmnigentSessions()
    if sessions.server.info(args.id).get("status") in sessions.driver.RUNNING:
        sessions.server.interrupt(args.id)  # `reap` alone keeps a running session that isn't stuck
    code = sessions.run("reap", args.id, "--force")
    if code or not sessions.server.info(args.id).get("archived"):
        return code or 1  # the line above says what holds it
    (Path.home() / SESSIONS / f"{args.id}.json").unlink()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser(
        "start", help="choose a harness and model, write the brief and start the agent"
    )
    s.set_defaults(run=start)
    s.add_argument("--role", required=True, help="lead, worker, verifier or helper, or a role file")
    s.add_argument(
        "--pr", type=int, help="the PR it works on; a verifier's risk entry is read for it"
    )
    s.add_argument("--harness", help="in place of the loop config's; `harnesses:` must allow it")
    s.add_argument("--model")
    s.add_argument("--effort")
    s.add_argument("--author", help="who wrote what a verifier reads: <harness>[/<model>/<effort>]")
    s.add_argument(
        "--title", help="an Omnigent session's name (default: the role and the report's name)"
    )
    s.add_argument("--workspace", default=".", help="the checkout it works in (default: this one)")
    s.add_argument("brief", help="the task's specifics: a file, or the text itself")
    s.add_argument("report", help="the file it writes its report to")
    w = sub.add_parser("wait", help="wait for an agent's report")
    w.set_defaults(run=wait)
    w.add_argument("id")
    w.add_argument("--timeout", type=float, help="seconds")
    m = sub.add_parser("message", help="go on with an agent's conversation, for a new report")
    m.set_defaults(run=message)
    m.add_argument("id")
    m.add_argument("text", help="a file, or the message itself")
    sub.add_parser("list", help="the agents started here and not closed").set_defaults(run=listing)
    c = sub.add_parser("close", help="stop an agent and everything it started")
    c.set_defaults(run=close)
    c.add_argument("id")
    args = parser.parse_args(argv)
    try:
        return int(args.run(args))
    except (Fail, local_backend.Refused, OSError, subprocess.SubprocessError) as e:
        print(f"agents: {e}", file=sys.stderr)
        return getattr(e, "code", 1)


if __name__ == "__main__":
    sys.exit(main())
