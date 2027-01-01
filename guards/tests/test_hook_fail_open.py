"""A hook command of the pack whose script is gone must not block a Bash call (#2773).

A PreToolUse hook that exits 2 blocks the call (Claude Code's hooks reference: "Exit code 2 ... blocking
error"), and `python3 <missing file>` exits 2. A consumer that upgrades across a hook move gets, from one `apm
install`, the new entries and the old ones, whose files the same install deleted; so every Bash call was refused.
The pack's commands skip a missing script with one stderr line naming it (#3885) and exit 0, and pass the script's own
exit code through when it is there. Since #4288 that script is `dispatch.py`, which does the same for each guard it
runs (guards-hooks/tests/test_hook_dispatcher.py).
They are a test and a plain `python3 <script>`, since apm 0.39.3 drops a hook command it cannot verify (a brace
group, an assignment: #3395).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

HOOKS_PACKAGE = Path(__file__).resolve().parents[2] / "guards-hooks"
COMMANDS = [
    hook["command"]
    for rows in json.loads((HOOKS_PACKAGE / "hooks" / "hooks-claude.json").read_text())[
        "hooks"
    ].values()
    for entry in rows
    for hook in entry["hooks"]
]


def _run(command: str, root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", "-c", command],
        env={"PATH": "/usr/bin:/bin", "CLAUDE_PLUGIN_ROOT": str(root)},
        input='{"tool_name": "Bash", "tool_input": {"command": "echo hi"}}',
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_pack_ships_one_dispatcher_command_per_matcher() -> None:
    assert [c.split("hooks/")[-1] for c in COMMANDS] == [
        'dispatch.py" PreToolUse Bash',
        'dispatch.py" PreToolUse Read',
        'dispatch.py" PostToolUse Bash',
    ]


@pytest.mark.parametrize("command", COMMANDS)
def test_a_command_has_no_construct_apm_cannot_verify_a_script_path_in(command: str) -> None:
    """apm 0.39.3 drops a hook entry whose command has a brace group, an assignment or a subshell (#3395)."""
    plain = command.replace("${CLAUDE_PLUGIN_ROOT}", "ROOT")  # the one expansion apm rewrites
    for segment in plain.replace("||", ";").replace("&&", ";").split(";"):
        assert "=" not in segment.split()[0], f"assignment in {segment!r}"
    assert not any(token in plain for token in ("{", "}", "(", ")", "`", "$"))


@pytest.mark.parametrize("command", COMMANDS)
def test_a_command_whose_script_is_missing_exits_zero_and_names_it_on_stderr(
    command: str, tmp_path: Path
) -> None:
    """A consumer whose install lost a guard is told so, instead of running unguarded without a word (#3885)."""
    script = command.split("hooks/")[1].split('"')[0]
    result = _run(command, tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stderr == f"guards-hooks: hooks/{script} is missing, so its guards are off\n"
    assert result.stdout == ""


@pytest.mark.parametrize("command", COMMANDS)
def test_a_command_passes_its_scripts_exit_code_through(command: str, tmp_path: Path) -> None:
    script = command.split("hooks/")[1].split('"')[0]
    (tmp_path / "hooks").mkdir()
    (tmp_path / "hooks" / script).write_text("import sys\nsys.exit(2)\n")
    assert _run(command, tmp_path).returncode == 2  # a real block still blocks
