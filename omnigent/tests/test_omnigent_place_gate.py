"""omnigent_agent.py place-gate: the gate goes to the Placement host with a free slot and the lowest load (#1139); it
was the gatekeeper's `local-ci --place` until #4680, and the tests moved here with it: the caller now passes the
command to place, so each test hands it the command `--place` used to run there."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest
from test_omnigent_agent import omnigent_agent

# a stand-in for omnigent_agent.py: gate-host answers `$CHOOSE`, gate-run records its argv and exits `$RUN_EXIT`
AGENT = """\
import os, sys
cmd = sys.argv[1]
with open(os.environ["CALLS"], "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
if cmd == "gate-host":
    print(os.environ["CHOOSE"])
else:
    sys.exit(int(os.environ["RUN_EXIT"]))
"""


@pytest.fixture
def agent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    script = tmp_path / "omnigent_agent.py"
    script.write_text(AGENT)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    calls = tmp_path / "calls"
    monkeypatch.setenv("CALLS", str(calls))
    monkeypatch.setenv("RUN_EXIT", "7")
    monkeypatch.setattr(omnigent_agent, "own_script", lambda: script)
    monkeypatch.setattr(omnigent_agent, "checkout_root", lambda _workspace: str(tmp_path))
    return calls


# what `approvals.py local-ci --record --place` ran there, with no --place
COMMAND = ["uv", "run", "approvals.py", "local-ci", "--record"]


def test_a_host_with_a_free_slot_runs_the_gate_and_its_exit_code_is_returned(
    agent: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CHOOSE", "PICK node-b far")
    code = omnigent_agent.placed_gate(COMMAND)
    assert code == 7
    chooser, run = agent.read_text().splitlines()
    assert (
        chooser == "gate-host"
    )  # the chooser picks by each host's capabilities: the repo names no host (#4040)
    assert run.startswith("gate-run --host node-b --checkout ")
    assert run.endswith(
        "-- uv run approvals.py local-ci --record"
    )  # the same command there, with no --place
    assert "gate placed on node-b" in capsys.readouterr().err


def test_with_no_host_readable_the_gate_stays_here_and_one_line_says_why(
    agent: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CHOOSE", "STAY node-a: gate slots not readable; node-b: offline")
    assert omnigent_agent.placed_gate(COMMAND) is None
    err = capsys.readouterr().err.strip().splitlines()
    assert err == ["local-ci: gate stays here: node-a: gate slots not readable; node-b: offline"]
    assert agent.read_text().count("gate-run") == 0


def test_a_run_on_the_picked_host_that_gives_no_result_leaves_the_gate_here(
    agent: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CHOOSE", "PICK node-b far")
    monkeypatch.setenv("RUN_EXIT", "125")
    assert omnigent_agent.placed_gate(COMMAND) is None
    assert "gate stays here: the run on node-b gave no result" in capsys.readouterr().err


def test_a_pick_of_this_host_runs_the_gate_here(
    agent: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CHOOSE", "PICK node-here here")
    assert omnigent_agent.placed_gate(COMMAND) is None
    assert "gate-run" not in agent.read_text()


def test_place_gate_runs_the_command_here_when_the_gate_stays_and_passes_its_exit(
    agent: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`place-gate -- <command>`: a gate that stays here runs the command here, its exit code the verb's; a far
    pick returns the far run's; no command is a usage error (#4680)."""
    monkeypatch.setenv("CHOOSE", "STAY no host fits")
    ran = tmp_path / "ran"
    assert omnigent_agent.place_gate(["--", "sh", "-c", f"touch {ran}; exit 5"]) == 5
    assert ran.exists() and "gate-run" not in agent.read_text()
    monkeypatch.setenv("CHOOSE", "PICK node-b far")
    ran.unlink()
    assert omnigent_agent.place_gate(["sh", "-c", f"touch {ran}"]) == 7
    assert not ran.exists()
    assert omnigent_agent.place_gate(["--"]) == 2
