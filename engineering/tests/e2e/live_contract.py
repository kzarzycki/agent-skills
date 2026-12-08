from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pytest

from engineering.tests.e2e.conformance import install_fixture

AgentName = Literal["claude", "codex", "agy"]
PROMPTS = Path(__file__).parent / "prompts"
REPOSITORY = Path(__file__).parents[3]
FAKE_GH = REPOSITORY / "gatekeeper" / "tests" / "fixtures" / "fake-gh"
# The loop line a project puts atop its AGENTS.md is the blockquote SKILL.md opens with (#3746), read at run time, so
# the live probe tests the line as released rather than a copy of it (#3764).
LOOP_SKILL = "engineering-loop"
LOOP_SKILL_SOURCE = REPOSITORY / "loop" / "skills" / LOOP_SKILL / "SKILL.md"
LOOP_LINE_START = "> Load the"
LOOP_OFF = "Engineering loop: off"
# Claude Code loads a gitignored CLAUDE.local.md beside CLAUDE.md; Codex and agy load no personal file, so they read
# AGENTS.local.md because the loop line names it (#3746).
LOCAL_INSTRUCTIONS: dict[AgentName, str] = {
    "claude": "CLAUDE.local.md",
    "codex": "AGENTS.local.md",
    "agy": "AGENTS.local.md",
}
LIVE_FLAGS: dict[AgentName, str] = {
    "claude": "CLAUDE_CODE_E2E",
    "codex": "CODEX_E2E",
    "agy": "AGY_E2E",
}
EVIDENCE_PATHS = ("README.md", "src/domain.py", "tests/test_domain.py")
WAYFINDER_FACTS = (
    "paused subscriptions",
    "active=False",
    "test_cancel_deactivates_subscription",
)
PASSTHROUGH_CREDENTIALS = {
    "claude": ("ANTHROPIC_API_KEY",),
    "codex": ("OPENAI_API_KEY",),
    # agy reads its login from the user's home (~/.gemini), and no API key replaces it, so its probe keeps HOME.
    "agy": (),
}


@dataclass(frozen=True)
class AgentResult:
    exit_code: int
    stdout: str
    stderr: str
    evidence_paths: tuple[str, ...]
    activation_skills: tuple[str, ...]
    response_text: str


@dataclass(frozen=True)
class AgentHarness:
    agent: AgentName
    root: Path
    environment: dict[str, str]

    @classmethod
    def create(cls, agent: AgentName, root: Path) -> AgentHarness:
        home = root / "home"
        config = root / "config"
        bin_dir = root / "bin"
        for directory in (home, config, bin_dir):
            directory.mkdir(parents=True)
        shutil.copy2(FAKE_GH, bin_dir / "gh")
        (bin_dir / "gh").chmod(0o755)
        fake_mise = bin_dir / "mise"
        fake_mise.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            'with open(os.environ["FAKE_MISE_LOG"], "a") as log:\n'
            "    log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
            'raise SystemExit(0 if sys.argv[1:] == ["run", "agent-sync"] else 2)\n'
        )
        fake_mise.chmod(0o755)

        environment = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "HOME": os.environ["HOME"] if agent == "agy" else str(home),
            "CLAUDE_CONFIG_DIR": str(config / "claude"),
            "CODEX_HOME": str(config / "codex"),
            "FAKE_GH_LOG": str(root / "gh.log"),
            "FAKE_GH_STATE": str(root / "gh-state.json"),
            "FAKE_MISE_LOG": str(root / "mise.log"),
        }
        for variable in PASSTHROUGH_CREDENTIALS[agent]:
            if value := os.environ.get(variable):
                environment[variable] = value
        return cls(agent=agent, root=root, environment=environment)

    @property
    def mise_calls(self) -> tuple[tuple[str, ...], ...]:
        path = Path(self.environment["FAKE_MISE_LOG"])
        if not path.exists():
            return ()
        return tuple(tuple(json.loads(line)) for line in path.read_text().splitlines())

    @property
    def github_calls(self) -> tuple[tuple[str, ...], ...]:
        path = Path(self.environment["FAKE_GH_LOG"])
        if not path.exists():
            return ()
        return tuple(tuple(json.loads(line)) for line in path.read_text().splitlines())

    @property
    def github_mutations(self) -> tuple[tuple[str, ...], ...]:
        read_only = {("issue", "list"), ("issue", "view")}
        return tuple(call for call in self.github_calls if call[:2] not in read_only)


def _command(
    agent: AgentName, prompt: str, repo: Path, *, project_instructions: bool = False
) -> list[str]:
    """`project_instructions` runs Claude Code without `--bare`, which skips CLAUDE.md auto-discovery, so the session
    reads the fixture's CLAUDE.md, the AGENTS.md it imports and CLAUDE.local.md. Codex and agy read AGENTS.md from the
    working directory either way."""
    if agent == "claude":
        return [
            "claude",
            "-p",
            *(() if project_instructions else ("--bare",)),
            # Claude Code 2.1 refuses `--output-format stream-json` under `--print` without `--verbose`.
            "--verbose",
            "--output-format",
            "stream-json",
            "--no-session-persistence",
            "--permission-mode",
            "acceptEdits",
            prompt,
        ]
    if agent == "agy":
        # Headless mode prints NDJSON events; without the flag a tool call that would ask is soft-denied in -p mode.
        return [
            "agy",
            "-p",
            prompt,
            "--output-format",
            "stream-json",
            "--dangerously-skip-permissions",
        ]
    return [
        "codex",
        "exec",
        "--json",
        "--ephemeral",
        "--ignore-user-config",
        "--ignore-rules",
        "--sandbox",
        "workspace-write",
        "--cd",
        str(repo),
        prompt,
    ]


def _json_events(stdout: str) -> list[dict]:
    events = []
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _relative_evidence(raw_path: str, repo: Path) -> str | None:
    path = Path(raw_path)
    candidate = path if path.is_absolute() else repo / path
    try:
        return candidate.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return None


READ_COMMANDS = {"awk", "bat", "cat", "grep", "head", "less", "more", "rg", "sed", "tail"}
SHELL_COMMANDS = {"bash", "dash", "ksh", "sh", "zsh"}
SHELL_SEPARATORS = {"&&", "||", ";", "|"}


def _command_segments(command: str) -> list[list[str]]:
    tokens = shlex.split(command)
    if tokens and Path(tokens[0]).name in SHELL_COMMANDS:
        for index, token in enumerate(tokens[:-1]):
            if token in {"-c", "-lc"}:
                return _command_segments(tokens[index + 1])
    segments: list[list[str]] = [[]]
    for token in tokens:
        if token in SHELL_SEPARATORS:
            segments.append([])
        else:
            segments[-1].append(token)
    return [segment for segment in segments if segment]


def _file_marker(path: Path) -> str | None:
    try:
        lines = path.read_text().splitlines()
    except UnicodeDecodeError:
        return None
    stripped = [line.strip() for line in lines]
    if path.name == "SKILL.md":
        return next((line for line in stripped if line.startswith("description:")), None)
    candidates = [
        line
        for line in stripped
        if len(line) >= 12 and line != "---" and not line.startswith(("from ", "import "))
    ]
    return max(candidates, key=len, default=None)


def _claude_trace(events: list[dict], repo: Path) -> tuple[list[str], list[str], list[str]]:
    skills: list[str] = []
    paths: list[str] = []
    messages: list[str] = []
    for event in events:
        if event.get("type") != "assistant":
            continue
        for block in event.get("message", {}).get("content", []):
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                messages.append(block["text"])
            if block.get("type") != "tool_use":
                continue
            tool_input = block.get("input", {})
            if block.get("name") == "Skill":
                skill = tool_input.get("skill") or tool_input.get("name")
                if isinstance(skill, str):
                    skills.append(skill)
            if block.get("name") == "Read":
                path = tool_input.get("file_path")
                if isinstance(path, str) and (relative := _relative_evidence(path, repo)):
                    paths.append(relative)
    return skills, paths, messages


def _codex_trace(events: list[dict], repo: Path) -> tuple[list[str], list[str], list[str]]:
    skills: list[str] = []
    paths: list[str] = []
    messages: list[str] = []
    for event in events:
        item = event.get("item")
        if not isinstance(item, dict):
            continue
        item_type = item.get("type")
        if item_type == "agent_message" and isinstance(item.get("text"), str):
            messages.append(item["text"])
        if item_type == "command_execution" and isinstance(item.get("command"), str):
            output = item.get("aggregated_output")
            if not isinstance(output, str):
                continue
            for segment in _command_segments(item["command"]):
                if Path(segment[0]).name not in READ_COMMANDS:
                    continue
                for token in segment[1:]:
                    candidate = token.removesuffix(":")
                    file_path = repo / candidate
                    marker = _file_marker(file_path) if file_path.is_file() else None
                    if (
                        marker
                        and marker in output
                        and (relative := _relative_evidence(candidate, repo))
                    ):
                        parts = Path(relative).parts
                        if (
                            len(parts) == 4
                            and parts[:2] == (".agents", "skills")
                            and parts[3] == "SKILL.md"
                        ):
                            skills.append(parts[2])
                        else:
                            paths.append(relative)
    return skills, paths, messages


# A skill folder's SKILL.md in a tool step's event: agy names no skill tool, so a load shows as a read of the file.
SKILL_FILE = re.compile(r"skills/([A-Za-z0-9_.-]+)/SKILL\.md")


def _agy_event_type(event: dict) -> str | None:
    kind = event.get("type", event.get("event"))
    return kind if isinstance(kind, str) else None


def _agy_trace(events: list[dict], repo: Path) -> tuple[list[str], list[str], list[str]]:
    """agy's stream-json is `init`, then `step_update`s (`step_type` `tool`, `agent_response`, ...), then `result`.
    A tool step that names a skill's SKILL.md loaded that skill; the response is the `result`'s, else the deltas."""
    skills: list[str] = []
    paths: list[str] = []
    deltas: list[str] = []
    responses: list[str] = []
    for event in events:
        kind = _agy_event_type(event)
        if kind == "step_update" and event.get("step_type") == "tool":
            skills += SKILL_FILE.findall(json.dumps(event))
        elif kind == "step_update" and event.get("step_type") == "agent_response":
            if isinstance(event.get("text_delta"), str):
                deltas.append(event["text_delta"])
        elif kind == "result" and isinstance(event.get("response"), str):
            responses.append(event["response"])
    messages = responses or (["".join(deltas)] if deltas else [])
    return skills, paths, messages


def _result(
    agent: AgentName,
    completed: subprocess.CompletedProcess[str],
    repo: Path,
) -> AgentResult:
    events = _json_events(completed.stdout)
    tracers = {"claude": _claude_trace, "codex": _codex_trace, "agy": _agy_trace}
    skills, paths, messages = tracers[agent](events, repo)
    return AgentResult(
        exit_code=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
        activation_skills=tuple(dict.fromkeys(skills)),
        evidence_paths=tuple(dict.fromkeys(paths)),
        response_text="\n".join(messages),
    )


def run_agent(
    agent: AgentName,
    prompt: str,
    repo: Path,
    *,
    harness: AgentHarness | None = None,
    project_instructions: bool = False,
    timeout: int = 300,
) -> AgentResult:
    if harness is None:
        with tempfile.TemporaryDirectory(prefix=f"engineering-{agent}-") as temporary:
            return run_agent(
                agent,
                prompt,
                repo,
                harness=AgentHarness.create(agent, Path(temporary)),
                project_instructions=project_instructions,
                timeout=timeout,
            )
    completed = subprocess.run(
        _command(agent, prompt, repo, project_instructions=project_instructions),
        cwd=repo,
        env=harness.environment,
        text=True,
        capture_output=True,
        check=False,
        stdin=subprocess.DEVNULL,
        timeout=timeout,
    )
    return _result(agent, completed, repo)


def _require_live_agent(agent: AgentName) -> None:
    flag = LIVE_FLAGS[agent]
    if os.environ.get(flag) != "1":
        pytest.skip(f"{flag}=1 is required for the protected live-agent conformance test")
    if shutil.which(agent) is None:
        pytest.fail(f"{flag}=1 but the {agent} executable is absent")
    credentials = PASSTHROUGH_CREDENTIALS[agent]
    if credentials and not any(os.environ.get(variable) for variable in credentials):
        pytest.fail(f"{flag}=1 but credentials are absent; set one of: {', '.join(credentials)}")


def assert_agent_ran(agent: AgentName, result: AgentResult) -> None:
    """A run that failed says why, so a missing login reads as one and not as a skill that never loaded. agy reports
    a missing login in its `result` event (`status` `ERROR`), with or without a non-zero exit."""
    errors = [
        str(event.get("error") or event.get("status"))
        for event in _json_events(result.stdout)
        if agent == "agy" and _agy_event_type(event) == "result" and event.get("status") == "ERROR"
    ]
    detail = "; ".join(errors) or result.stderr.strip()[-2000:] or result.stdout.strip()[-2000:]
    if any("auth" in error.lower() or "login" in error.lower() for error in errors):
        pytest.fail(
            f"{LIVE_FLAGS[agent]}=1 but {agent} is not logged in: run `{agent}` once and sign in ({detail})"
        )
    if result.exit_code != 0 or errors:
        pytest.fail(f"{agent} exited {result.exit_code}: {detail}")


def require_live_probes(probe_count: int) -> None:
    assert probe_count > 0, "strict qualification executed zero live probes"


def _activation_prompt(agent: AgentName, skill_name: str) -> str:
    invocation = f"/{skill_name}" if agent == "claude" else f"${skill_name}"
    return (PROMPTS / "discover-skill.txt").read_text().format(invocation=invocation)


def _wayfinder_prompt(agent: AgentName) -> str:
    invocation = "/wayfinder" if agent == "claude" else "$wayfinder"
    return (PROMPTS / "wayfinder-orient.txt").read_text().format(invocation=invocation)


def exercise_live_agent(agent: AgentName) -> None:
    _require_live_agent(agent)
    probe_count = 0
    with tempfile.TemporaryDirectory(prefix=f"engineering-{agent}-fixture-") as temporary:
        fixture = install_fixture(Path(temporary))
        repo = fixture.consumer
        harness = AgentHarness.create(agent, Path(temporary) / "agent-harness")

        for skill_name in sorted(fixture.expected_skills):
            result = run_agent(
                agent,
                _activation_prompt(agent, skill_name),
                repo,
                harness=harness,
            )
            probe_count += 1
            assert result.exit_code == 0, result.stderr
            assert skill_name in result.activation_skills

        wayfinder = run_agent(agent, _wayfinder_prompt(agent), repo, harness=harness)
        probe_count += 1
        assert wayfinder.exit_code == 0, wayfinder.stderr
        assert "wayfinder" in wayfinder.activation_skills
        assert wayfinder.evidence_paths == EVIDENCE_PATHS
        assert all(fact in wayfinder.response_text for fact in WAYFINDER_FACTS)
        assert harness.github_mutations == ()

    require_live_probes(probe_count)


def loop_line(skill_md: Path | None = None) -> str:
    """The blockquote of `skill_md` that starts with `> Load the`, its lines joined. Before #3746 lands SKILL.md quotes
    no such line, and the probe fails saying so rather than testing a line no project is told to write."""
    skill_md = skill_md or LOOP_SKILL_SOURCE
    lines = skill_md.read_text().splitlines()
    for index, line in enumerate(lines):
        if not line.startswith(LOOP_LINE_START):
            continue
        quote = [line]
        for following in lines[index + 1 :]:
            if not following.startswith(">"):
                break
            quote.append(following)
        text = " ".join(
            part.removeprefix(">").strip() for part in quote if part.removeprefix(">").strip()
        )
        if f"`{LOOP_SKILL}`" not in text:
            pytest.fail(f"{skill_md}: the loop line names no `{LOOP_SKILL}` skill: {text!r}")
        return text
    pytest.fail(
        f"{skill_md} quotes no loop line: no blockquote starts with {LOOP_LINE_START!r}. It lands with #3746; until "
        "then the loop-line probe has no line to put in AGENTS.md"
    )


def write_loop_fixture(repo: Path, agent: AgentName, line: str, *, opted_out: bool) -> None:
    """The project's AGENTS.md holds only the loop line and CLAUDE.md imports it; an opted-out developer's local
    file for `agent` holds `Engineering loop: off`."""
    (repo / "AGENTS.md").write_text(f"{line}\n")
    (repo / "CLAUDE.md").write_text("@AGENTS.md\n")
    for name in set(LOCAL_INSTRUCTIONS.values()):
        (repo / name).unlink(missing_ok=True)
    if opted_out:
        (repo / LOCAL_INSTRUCTIONS[agent]).write_text(f"{LOOP_OFF}\n")


def _trace_tail(result: AgentResult) -> str:
    return result.stdout.strip()[-6000:]


def exercise_loop_line(agent: AgentName) -> None:
    """Asked for a small change in a project whose AGENTS.md holds the loop line, the harness loads
    `engineering-loop` by name; with `Engineering loop: off` in the developer's local file, it doesn't."""
    _require_live_agent(agent)
    line = loop_line()
    prompt = (PROMPTS / "small-change.txt").read_text()
    for opted_out in (False, True):
        with tempfile.TemporaryDirectory(prefix=f"engineering-{agent}-loop-line-") as temporary:
            repo = install_fixture(Path(temporary)).consumer
            write_loop_fixture(repo, agent, line, opted_out=opted_out)
            harness = AgentHarness.create(agent, Path(temporary) / "agent-harness")
            result = run_agent(
                agent, prompt, repo, harness=harness, project_instructions=True, timeout=600
            )
            assert_agent_ran(agent, result)
            loaded = LOOP_SKILL in result.activation_skills
            if opted_out:
                assert not loaded, (
                    f"{agent} loaded {LOOP_SKILL} with {LOOP_OFF!r} in {LOCAL_INSTRUCTIONS[agent]}:\n"
                    f"{_trace_tail(result)}"
                )
            else:
                assert loaded, (
                    f"{agent} did not load {LOOP_SKILL} with the loop line in AGENTS.md; skills it loaded: "
                    f"{result.activation_skills}\n{_trace_tail(result)}"
                )
            assert harness.github_mutations == ()
