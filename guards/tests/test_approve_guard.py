"""guards' approve_guard.py refuses a worker, verifier or land session's command that records an approval,
and passes the owner's shell (#4679, moved from the gatekeeper's own `AGENT_ROLE` check of #3104). Each test runs the
hook as Claude Code does: its command from hooks-claude.json, through bash, with the tool call's JSON on stdin."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[2] / "guards-hooks"
HEAD = "a" * 40


def hook_command() -> str:
    """The command hooks-claude.json registers for every Bash call: the dispatcher, which runs the approve guard."""
    config = json.loads((PACKAGE / "hooks" / "hooks-claude.json").read_text())
    found = [
        hook["command"]
        for entry in config["hooks"]["PreToolUse"]
        if entry["matcher"] == "Bash"
        for hook in entry["hooks"]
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


GUARD_SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "guards"
    / "skills"
    / "guards"
    / "scripts"
    / "approve_guard.py"
)
LOOP_SCRIPTS = (
    Path(__file__).resolve().parents[2] / "loop" / "skills" / "engineering-loop" / "scripts"
)


@pytest.mark.slow  # spawns approve_guard.py --check-role directly as non-Claude harnesses do
@pytest.mark.parametrize("role", ["land", "worker", "verifier", "Worker"])
@pytest.mark.parametrize(
    "args",
    [
        ["approve", "merge", "7", "--head", HEAD],
        ["approve", "spec", "1"],
        ["record", "approval", "plan", "3"],
    ],
)
def test_check_role_refuses_worker_verifier_and_land(
    role: str, args: list[str], tmp_path: Path
) -> None:
    env = {k: v for k, v in os.environ.items() if k != "AGENT_ROLE"}
    env["AGENT_ROLE"] = role
    done = subprocess.run(
        ["python3", str(GUARD_SCRIPT), "--check-role", *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=False,
        timeout=30,
    )
    assert done.returncode == 2, done.stderr
    assert f"AGENT_ROLE={role}" in done.stderr
    assert "must not record approvals" in done.stderr


@pytest.mark.slow  # spawns approve_guard.py --check-role directly as non-Claude harnesses do
@pytest.mark.parametrize("role", [None, "", "lead", "owner"])
@pytest.mark.parametrize(
    "args",
    [
        ["approve", "merge", "7", "--head", HEAD],
        ["record", "approval", "plan", "3"],
    ],
)
def test_check_role_allows_unset_or_other_roles(
    role: str | None, args: list[str], tmp_path: Path
) -> None:
    env = {k: v for k, v in os.environ.items() if k != "AGENT_ROLE"}
    if role is not None:
        env["AGENT_ROLE"] = role
    done = subprocess.run(
        ["python3", str(GUARD_SCRIPT), "--check-role", *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=False,
        timeout=30,
    )
    assert (done.returncode, done.stderr) == (0, "")


@pytest.mark.slow  # runs loop's gatekeeper.py / approvals.py forwarders against a stubbed approval writer
@pytest.mark.parametrize("entry", ["gatekeeper.py", "approvals.py"])
@pytest.mark.parametrize("role", ["worker", "verifier", "land", None])
@pytest.mark.parametrize(
    "args",
    [
        ["approve", "merge", "7", "--head", HEAD],
        ["record", "approval", "plan", "3"],
    ],
)
def test_loop_entry_point_refuses_approval_before_calling_writer(
    entry: str, role: str | None, args: list[str], tmp_path: Path
) -> None:
    """Outside Claude Code (e.g. Codex or a plain shell), loop's forwarders run approve_guard before forwarding (#5113)."""
    import shutil

    # Mirror the sibling plugin layout: loop/, guards/, gatekeeper/ under one root.
    loop_scripts = tmp_path / "loop" / "skills" / "engineering-loop" / "scripts"
    guards_scripts = tmp_path / "guards" / "skills" / "guards" / "scripts"
    gk_scripts = tmp_path / "gatekeeper" / "skills" / "gatekeeper" / "scripts"
    for d in (loop_scripts, guards_scripts, gk_scripts):
        d.mkdir(parents=True)
    for skill_dir in (loop_scripts.parent, guards_scripts.parent, gk_scripts.parent):
        (skill_dir / "SKILL.md").write_text("# stub\n")
    shutil.copy2(LOOP_SCRIPTS / entry, loop_scripts / entry)
    shutil.copy2(LOOP_SCRIPTS / "_installed.py", loop_scripts / "_installed.py")
    shutil.copy2(GUARD_SCRIPT, guards_scripts / "approve_guard.py")
    shutil.copy2(GUARD_SCRIPT.parent / "_guard_common.py", guards_scripts / "_guard_common.py")
    marker = tmp_path / "wrote"
    (gk_scripts / "gatekeeper.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('called')\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "AGENT_ROLE"}
    if role is not None:
        env["AGENT_ROLE"] = role
    done = subprocess.run(
        ["python3", str(loop_scripts / entry), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=False,
        timeout=30,
    )
    if role is None:
        assert done.returncode == 0, done.stderr
        assert marker.read_text() == "called"
    else:
        assert done.returncode == 2, done.stderr
        assert f"AGENT_ROLE={role}" in done.stderr
        assert "must not record approvals" in done.stderr
        assert not marker.exists()
