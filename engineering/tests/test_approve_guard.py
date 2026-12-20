"""gatekeeper-hooks' approve_guard.py refuses a worker, verifier or land session's command that records an approval,
and passes the owner's shell (#4679, moved from the gatekeeper's own `AGENT_ROLE` check of #3104). Each test runs the
hook as Claude Code does: its command from hooks-claude.json, through bash, with the tool call's JSON on stdin."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[2] / "gatekeeper-hooks"
HEAD = "a" * 40


def hook_command() -> str:
    """The approve guard's command as hooks-claude.json registers it for every Bash call."""
    config = json.loads((PACKAGE / "hooks" / "hooks-claude.json").read_text())
    found = [
        hook["command"]
        for entry in config["hooks"]["PreToolUse"]
        if entry["matcher"] == "Bash"
        for hook in entry["hooks"]
        if "approve_guard.py" in hook["command"]
    ]
    assert len(found) == 1
    return found[0]


def run_hook(command: str, role: str | None, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "AGENT_ROLE"}
    env["CLAUDE_PLUGIN_ROOT"] = str(PACKAGE)
    if role is not None:
        env["AGENT_ROLE"] = role
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
    return subprocess.run(
        ["bash", "-c", hook_command()],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=False,
        timeout=30,
    )


APPROVALS = [
    f"uv run gatekeeper/skills/gatekeeper/scripts/approvals.py approve merge 7 --head {HEAD}",
    "uv run --script .claude/skills/gatekeeper/scripts/gatekeeper.py approve spec 1",
    f"python3 approvals.py approve breakglass 7 --head {HEAD} --reason flake",
    "uv run scripts/gatekeeper.py record approval plan 3",
    "cd /tmp && uv run approvals.py approve spec 1 && echo done",
    "bash -c 'uv run approvals.py approve spec 1'",
]


@pytest.mark.slow  # spawns the hook as Claude Code does, through bash and python3
@pytest.mark.parametrize("role", ["land", "worker", "verifier", "Worker"])
@pytest.mark.parametrize("command", APPROVALS)
def test_a_worker_verifier_or_land_session_cannot_record_an_approval(
    role: str, command: str, tmp_path: Path
) -> None:
    done = run_hook(command, role, tmp_path)
    assert done.returncode == 2, done.stderr
    assert f"AGENT_ROLE={role}" in done.stderr
    assert "must not record approvals" in done.stderr


@pytest.mark.slow  # spawns the hook as Claude Code does, through bash and python3
@pytest.mark.parametrize("role", [None, "", "lead", "owner"])
@pytest.mark.parametrize("command", APPROVALS)
def test_an_unset_or_other_role_records_approvals_as_before(
    role: str | None, command: str, tmp_path: Path
) -> None:
    done = run_hook(command, role, tmp_path)
    assert (done.returncode, done.stderr) == (0, "")


@pytest.mark.slow  # spawns the hook as Claude Code does, through bash and python3
def test_a_command_that_assigns_itself_a_refused_role_is_refused(tmp_path: Path) -> None:
    done = run_hook("AGENT_ROLE=verifier uv run approvals.py approve spec 1", None, tmp_path)
    assert done.returncode == 2
    assert "AGENT_ROLE=verifier" in done.stderr


@pytest.mark.slow  # spawns the hook as Claude Code does, through bash and python3
@pytest.mark.parametrize(
    ("command", "code"),
    [
        ("AGENT_ROLE=lead AGENT_ROLE=worker uv run approvals.py approve spec 1", 2),
        ("env AGENT_ROLE=lead AGENT_ROLE=verifier uv run approvals.py approve spec 1", 2),
        ("AGENT_ROLE=worker AGENT_ROLE=lead uv run approvals.py approve spec 1", 0),
    ],
)
def test_the_last_of_several_role_assignments_decides_as_the_shell_runs_it(
    command: str, code: int, tmp_path: Path
) -> None:
    """The shell runs a command with the last of several assignments to one name, so the hook reads that one (#4734)."""
    done = run_hook(command, None, tmp_path)
    assert done.returncode == code, done.stderr


@pytest.mark.slow  # spawns the hook as Claude Code does, through bash and python3
def test_a_session_cannot_clear_its_own_role_for_one_command(tmp_path: Path) -> None:
    done = run_hook("AGENT_ROLE= uv run approvals.py approve spec 1", "worker", tmp_path)
    assert done.returncode == 2


@pytest.mark.slow  # spawns the hook as Claude Code does, through bash and python3
@pytest.mark.parametrize(
    "command",
    [
        "uv run approvals.py check merge 7",
        "uv run approvals.py record verdict 7 report.md",
        "uv run approvals.py land 7",
        "rg -n approve gatekeeper/skills/gatekeeper/scripts/approvals.py",
        "echo approve",
        "git log --grep approval",
    ],
)
def test_a_worker_runs_every_other_gatekeeper_verb(command: str, tmp_path: Path) -> None:
    done = run_hook(command, "worker", tmp_path)
    assert (done.returncode, done.stderr) == (0, "")


@pytest.mark.slow  # spawns the hook as Claude Code does, through bash and python3
@pytest.mark.parametrize("stdin", ["not json", "[]", '{"tool_name": "Edit"}'])
def test_input_it_cannot_read_is_allowed(stdin: str, tmp_path: Path) -> None:
    env = {**os.environ, "CLAUDE_PLUGIN_ROOT": str(PACKAGE), "AGENT_ROLE": "worker"}
    done = subprocess.run(
        ["bash", "-c", hook_command()],
        input=stdin,
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=30,
    )
    assert done.returncode == 0
