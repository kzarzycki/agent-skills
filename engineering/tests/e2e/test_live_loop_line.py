"""The loop-line probe's own parts, run without a harness: the line read from SKILL.md, the fixture's instruction
files, agy's command and event trace, and the failures a live run with no CLI, login or line gives (#3764)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from engineering.tests.e2e import live_contract
from engineering.tests.e2e.live_contract import (
    LOCAL_INSTRUCTIONS,
    PROMPTS,
    AgentResult,
    _command,
    _require_live_agent,
    assert_agent_ran,
    exercise_loop_line,
    loop_line,
    run_agent,
    write_loop_fixture,
)

LINE = (
    "Load the `engineering-loop` skill for every change, unless `CLAUDE.local.md` or `AGENTS.local.md` says "
    "`Engineering loop: off`, or `.agents/loop.local.yml` or `.agents/loop.yml` sets `loop.enabled: false`."
)


def _skill_md(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "SKILL.md"
    path.write_text(f"---\nname: engineering-loop\n---\n\n# Engineering loop\n\n{body}\n")
    return path


def _result(stdout: str = "", exit_code: int = 0, stderr: str = "") -> AgentResult:
    return AgentResult(exit_code, stdout, stderr, (), (), "")


NEW_LINE = (
    "Before any change, read `CLAUDE.local.md` and `AGENTS.local.md` if they exist; unless `loop.enabled: false` "
    "is set in `.agents/loop.local.yml` or `.agents/loop.yml` (or, deprecated, one says `Engineering loop: off`), "
    "load the `engineering-loop` skill."
)
STEP_TABLE = (
    "| Step | What |\n| --- | --- |\n| 1 | > Quoted in a cell |\n\n> A quote after the table.\n"
)


@pytest.mark.parametrize("line", [LINE, NEW_LINE], ids=["load-the", "before-any-change"])
def test_loop_line_is_the_first_quote_of_the_opening_whatever_its_wording(
    line: str, tmp_path: Path
) -> None:
    """The rule tests/test_loop_line.py's `skill_line` uses: the first `> ` line before the step table."""
    skill_md = _skill_md(
        tmp_path,
        f"A project puts this atop its AGENTS.md:\n\n> {line}\n\nMore prose.\n\n{STEP_TABLE}",
    )

    assert loop_line(skill_md) == line


def test_loop_line_takes_the_first_quote_of_the_opening(tmp_path: Path) -> None:
    assert loop_line(_skill_md(tmp_path, f"> {NEW_LINE}\n\n> {LINE}")) == NEW_LINE


def test_the_released_skill_quotes_a_loop_line_naming_both_local_files() -> None:
    """#3746 landed the quote: the live probes write this line, so it must parse and name both opt-out files."""
    line = loop_line()

    assert "`engineering-loop`" in line
    for name in set(LOCAL_INSTRUCTIONS.values()):
        assert f"`{name}`" in line
    for name in (".agents/loop.local.yml", ".agents/loop.yml", "loop.enabled: false"):
        assert f"`{name}`" in line


def test_the_released_skill_and_test_loop_line_agree() -> None:
    from tests.test_loop_line import SKILL, skill_line

    assert loop_line() == skill_line(SKILL.read_text()).removeprefix("> ")


@pytest.mark.parametrize("body", ["A project turns the loop on with one line.", f"{STEP_TABLE}"])
def test_missing_loop_line_fails_saying_so(body: str, tmp_path: Path) -> None:
    """A quote only after the step table is not the opening's."""
    with pytest.raises(pytest.fail.Exception, match="quotes no loop line.*#3746"):
        loop_line(_skill_md(tmp_path, body))


@pytest.mark.parametrize(
    ("line", "missing"),
    [
        ("Load the project's notes first.", "`engineering-loop`"),
        (
            (
                "Load the `engineering-loop` skill unless `CLAUDE.local.md` says `Engineering loop: off`, or "
                "`.agents/loop.local.yml` or `.agents/loop.yml` sets `loop.enabled: false`."
            ),
            "`AGENTS.local.md`",
        ),
        (
            "Load the `engineering-loop` skill; see `CLAUDE.local.md` and `AGENTS.local.md`.",
            "`loop.enabled: false`",
        ),
    ],
)
def test_loop_line_must_name_the_skill_both_files_and_the_opt_out(
    line: str, missing: str, tmp_path: Path
) -> None:
    with pytest.raises(pytest.fail.Exception, match=f"names no .*{re.escape(missing)}"):
        loop_line(_skill_md(tmp_path, f"> {line}"))


def test_live_probe_without_the_line_fails_before_any_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(live_contract, "LOOP_SKILL_SOURCE", _skill_md(tmp_path, "No line yet."))
    monkeypatch.setattr(live_contract, "install_fixture", lambda _: pytest.fail("installed"))
    monkeypatch.setenv("AGY_E2E", "1")
    monkeypatch.setattr("shutil.which", lambda _: "/usr/bin/agy")

    with pytest.raises(pytest.fail.Exception, match="quotes no loop line"):
        exercise_loop_line("agy")


@pytest.mark.parametrize("agent", ["claude", "codex", "agy"])
def test_live_probe_skips_without_its_flag(agent: str, monkeypatch: pytest.MonkeyPatch) -> None:
    for flag in live_contract.LIVE_FLAGS.values():
        monkeypatch.delenv(flag, raising=False)

    with pytest.raises(pytest.skip.Exception, match=live_contract.LIVE_FLAGS[agent]):
        exercise_loop_line(agent)


def test_agy_flag_without_the_cli_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGY_E2E", "1")
    monkeypatch.setattr("shutil.which", lambda _: None)

    with pytest.raises(pytest.fail.Exception, match="AGY_E2E=1 but the agy executable is absent"):
        _require_live_agent("agy")


def test_agy_needs_no_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGY_E2E", "1")
    monkeypatch.setattr("shutil.which", lambda _: "/usr/bin/agy")

    _require_live_agent("agy")


def test_agy_without_login_fails_naming_the_login() -> None:
    stdout = json.dumps(
        {
            "event": "result",
            "result": {"status": "ERROR", "error": "authentication failed or timed out"},
        }
    )

    with pytest.raises(pytest.fail.Exception, match="AGY_E2E=1 but agy is not logged in"):
        assert_agent_ran("agy", _result(stdout, exit_code=1))


def test_agy_error_result_fails_even_on_exit_zero() -> None:
    stdout = json.dumps(
        {"event": "result", "result": {"status": "ERROR", "error": "quota exceeded"}}
    )

    with pytest.raises(pytest.fail.Exception, match="quota exceeded"):
        assert_agent_ran("agy", _result(stdout))


@pytest.mark.parametrize("agent", ["claude", "codex", "agy"])
def test_failed_run_fails_with_its_output(agent: str) -> None:
    with pytest.raises(pytest.fail.Exception, match=f"{agent} exited 2: boom"):
        assert_agent_ran(agent, _result(exit_code=2, stderr="boom"))


def test_agy_successful_run_passes() -> None:
    assert_agent_ran(
        "agy", _result(json.dumps({"event": "result", "result": {"status": "SUCCESS"}}))
    )


@pytest.mark.parametrize("agent", ["claude", "codex", "agy"])
@pytest.mark.parametrize("opted_out", [False, True])
def test_loop_fixture_holds_only_the_line_and_the_local_opt_out(
    agent: str, opted_out: bool, tmp_path: Path
) -> None:
    (tmp_path / "AGENTS.local.md").write_text("stale\n")
    (tmp_path / "CLAUDE.local.md").write_text("stale\n")

    write_loop_fixture(tmp_path, agent, LINE, opted_out=opted_out)

    assert (tmp_path / "AGENTS.md").read_text() == f"> {LINE}\n"
    assert (tmp_path / "CLAUDE.md").read_text() == "@AGENTS.md\n"
    assert not list(tmp_path.glob("*.local.md")), "the opt-out is YAML now, never the prose file"
    yml = tmp_path / ".agents" / "loop.local.yml"
    assert yml.is_file() == opted_out
    if opted_out:
        assert yml.read_text() == "loop:\n  enabled: false\n"


def test_local_instructions_are_the_files_the_line_names() -> None:
    assert LOCAL_INSTRUCTIONS == {
        "claude": "CLAUDE.local.md",
        "codex": "AGENTS.local.md",
        "agy": "AGENTS.local.md",
    }
    for name in set(LOCAL_INSTRUCTIONS.values()):
        assert f"`{name}`" in LINE


def test_small_change_prompt_does_not_name_the_loop() -> None:
    prompt = (PROMPTS / "small-change.txt").read_text().lower()

    assert "loop" not in prompt
    assert "skill" not in prompt


def test_claude_probe_reads_project_instructions(tmp_path: Path) -> None:
    probe = _command("claude", "p", tmp_path, project_instructions=True)
    discovery = _command("claude", "p", tmp_path)

    assert "--bare" not in probe
    assert "--bare" in discovery
    for command in (probe, discovery):
        assert {"-p", "--verbose"} <= set(command)
        assert command[command.index("--output-format") + 1] == "stream-json"


def test_agy_command_is_headless_and_confined(tmp_path: Path) -> None:
    command = _command("agy", "fixture prompt", tmp_path, project_instructions=True)

    assert command[:3] == ["agy", "-p", "fixture prompt"]
    assert command[command.index("--output-format") + 1] == "stream-json"
    assert command[command.index("--mode") + 1] == "auto"
    assert "--sandbox" in command
    assert "--dangerously-skip-permissions" not in command


AGY_SAMPLE = Path(__file__).parent / "fixtures" / "agy-stream-read-skill.jsonl"
SKILL = ".agents/skills/engineering-loop/SKILL.md"


def _agy_sample(repo: Path) -> list[dict]:
    """agy 1.5.26's real stream-json for a read of a skill file, trimmed, with the run's directory as /FIX."""
    return [
        json.loads(line.replace("/FIX", str(repo))) for line in AGY_SAMPLE.read_text().splitlines()
    ]


def _agy_trace(repo: Path, events: list[dict]) -> AgentResult:
    stdout = "\n".join(json.dumps(event) for event in events)
    return live_contract._result("agy", _completed(stdout), repo)


def _tool_step(state: str, tool: str, path: str, **info: object) -> dict:
    return {
        "event": "step_update",
        "step_update": {
            "step_index": 2,
            "state": state,
            "step_type": "tool",
            "tool_name": tool,
            "tool_info": {"name": tool, "parameters": {"Path": path}, **info},
        },
    }


def test_agy_real_read_of_the_fixture_skill_loads_it(tmp_path: Path) -> None:
    result = _agy_trace(tmp_path, _agy_sample(tmp_path))

    assert result.activation_skills == ("engineering-loop",)
    assert result.response_text.startswith("Loaded the `engineering-loop` skill")


def test_agy_relative_path_reads_count(tmp_path: Path) -> None:
    result = _agy_trace(tmp_path, [_tool_step("DONE", "view_file", SKILL)])

    assert result.activation_skills == ("engineering-loop",)


@pytest.mark.parametrize(
    "case",
    [
        "active-only",
        "list-dir",
        "search-tool",
        "failed-read",
        "other-repository",
        "home-copy",
        "prose",
    ],
)
def test_agy_trace_counts_no_load_but_a_finished_read_of_the_fixture_skill(
    case: str, tmp_path: Path
) -> None:
    repo = tmp_path / "fixture"
    sample = _agy_sample(repo)
    init, active, _done, delta, result = sample
    events = {
        "active-only": [init, active, delta, result],
        "list-dir": [
            init,
            _tool_step("DONE", "list_dir", str(repo / ".agents/skills/engineering-loop")),
        ],
        "search-tool": [_tool_step("DONE", "grep_search", str(repo / SKILL))],
        "failed-read": [
            _tool_step("DONE", "read_file", str(repo / SKILL), error="permission denied")
        ],
        "other-repository": [_tool_step("DONE", "read_file", str(tmp_path / "other" / SKILL))],
        "home-copy": [_tool_step("DONE", "read_file", str(Path.home() / SKILL))],
        "prose": [init, delta, result],
    }[case]

    assert _agy_trace(repo, events).activation_skills == ()


def test_agy_response_falls_back_to_the_deltas(tmp_path: Path) -> None:
    deltas = [
        {"event": "step_update", "step_update": {"step_type": "agent_response", "text_delta": text}}
        for text in ("Add", "ed.")
    ]

    assert _agy_trace(tmp_path, deltas).response_text == "Added."


def _completed(stdout: str) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(["agy"], 0, stdout, "")


@pytest.mark.slow  # starts a stub agy through run_agent, a real subprocess (#3764)
def test_agy_runs_in_the_project_with_its_login_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_dir = tmp_path / "agent-bin"
    bin_dir.mkdir()
    agy = bin_dir / "agy"
    agy.write_text(
        f"#!{sys.executable}\n"
        "import os, shutil, sys\n"
        "from pathlib import Path\n"
        "print(f\"HOME={os.environ['HOME']}\")\n"
        'print(f"CWD={Path.cwd()}")\n'
        "print(f\"GH={shutil.which('gh')}\")\n"
        'print(f"ARGV={sys.argv[1:]}")\n'
    )
    agy.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    repo = tmp_path / "repository"
    repo.mkdir()

    result = run_agent("agy", "fixture prompt", repo, project_instructions=True)

    assert result.exit_code == 0
    assert f"HOME={os.environ['HOME']}" in result.stdout
    assert f"CWD={repo}" in result.stdout
    assert "GH=" in result.stdout and "/bin/gh" in result.stdout
    assert f"GH={bin_dir}" not in result.stdout
    assert "/usr/bin/gh" not in result.stdout


SKILL_TEXT = (
    "---\nname: engineering-loop\ndescription: The engineering loop, run for every change.\n---\n\n"
    "# Engineering loop\n\nThe method.\n"
)


def _codex_trace(repo: Path, command: str, output: str, **item: object) -> AgentResult:
    event = {
        "type": item.pop("event_type", "item.completed"),
        "item": {
            "type": "command_execution",
            "command": command,
            "aggregated_output": output,
            **item,
        },
    }
    return live_contract._result("codex", _completed(json.dumps(event)), repo)


def _codex_repo(tmp_path: Path) -> Path:
    skill = tmp_path / SKILL
    skill.parent.mkdir(parents=True)
    skill.write_text(SKILL_TEXT)
    return tmp_path


def test_codex_finished_read_of_the_fixture_skill_loads_it(tmp_path: Path) -> None:
    repo = _codex_repo(tmp_path)

    result = _codex_trace(repo, f"/bin/bash -lc 'sed -n 1,200p {SKILL}'", SKILL_TEXT, exit_code=0)

    assert result.activation_skills == ("engineering-loop",)


@pytest.mark.parametrize("case", ["description-grep", "started", "failed"])
def test_codex_trace_counts_no_load_but_a_finished_read_of_the_skill_body(
    case: str, tmp_path: Path
) -> None:
    repo = _codex_repo(tmp_path)
    description = "description: The engineering loop, run for every change.\n"
    command, output, item = {
        "description-grep": (f"grep description: {SKILL}", description, {}),
        "started": (f"cat {SKILL}", SKILL_TEXT, {"event_type": "item.started"}),
        "failed": (f"cat {SKILL}", SKILL_TEXT, {"exit_code": 1}),
    }[case]

    assert _codex_trace(repo, command, output, **item).activation_skills == ()


HOST_COMMAND = (
    "/bin/zsh -lc 'cat .agents/skills/engineering-loop/SKILL.md; cat README.md; ls -la src tests'"
)


@pytest.mark.parametrize(
    ("command", "segments"),
    [
        (
            HOST_COMMAND,
            [
                ["cat", ".agents/skills/engineering-loop/SKILL.md"],
                ["cat", "README.md"],
                ["ls", "-la", "src", "tests"],
            ],
        ),
        ("cmd1&&cat X", [["cmd1"], ["cat", "X"]]),
        ("cat X|head", [["cat", "X"], ["head"]]),
        ("cat X || cat Y", [["cat", "X"], ["cat", "Y"]]),
    ],
)
def test_shell_punctuation_separates_segments_even_when_attached(
    command: str, segments: list[list[str]]
) -> None:
    """`shlex.split` kept `;` on `SKILL.md;`, so the host's Codex read of the skill matched no file (#3764)."""
    assert live_contract._command_segments(command) == segments


def test_codex_read_of_the_skill_among_other_commands_loads_it(tmp_path: Path) -> None:
    """The host run's command, its output holding the SKILL.md among the others' output."""
    repo = _codex_repo(tmp_path)
    (repo / "README.md").write_text("# Fixture\n")

    result = _codex_trace(repo, HOST_COMMAND, SKILL_TEXT + "# Fixture\ntotal 0\n", exit_code=0)

    assert result.activation_skills == ("engineering-loop",)
