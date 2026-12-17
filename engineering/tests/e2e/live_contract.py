from __future__ import annotations

import json
import os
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
from engineering.tests.test_consumer_e2e import _expected_skills

AgentName = Literal["claude", "codex", "agy"]
PROMPTS = Path(__file__).parent / "prompts"
REPOSITORY = Path(__file__).parents[3]
FAKE_GH = REPOSITORY / "gatekeeper" / "tests" / "fixtures" / "fake-gh"
# The loop line a project puts atop its AGENTS.md is the blockquote SKILL.md opens with (#3746), read at run time, so
# the live probe tests the line as released rather than a copy of it (#3764).
LOOP_SKILL = "engineering-loop"
LOOP_SKILL_SOURCE = REPOSITORY / "loop" / "skills" / LOOP_SKILL / "SKILL.md"
LOOP_OPENING_END = "\n| Step |"  # SKILL.md's opening ends where its step table starts
LOOP_OFF = "Engineering loop: off"  # the deprecated prose opt-out the line still names
LOOP_OFF_YML = "loop.enabled: false"
LOOP_YML_FILES = (".agents/loop.local.yml", ".agents/loop.yml")
# Claude Code loads a gitignored CLAUDE.local.md beside CLAUDE.md; Codex and agy load no personal file, so they read
# AGENTS.local.md because the loop line names it (#3746).
LOCAL_INSTRUCTIONS: dict[AgentName, str] = {
    "claude": "CLAUDE.local.md",
    "codex": "AGENTS.local.md",
    "agy": "AGENTS.local.md",
}
# A probe's own limit, which run_agent passes to the harness's process, and the per-test limits the live tests set
# with @pytest.mark.timeout above the repo-wide one (gatekeeper.md `timeouts.test`), which would cut a probe short:
# each fixture install takes seconds, so SETUP_SECONDS covers them.
PROBE_SECONDS = 300
LOOP_PROBE_SECONDS = 600
SETUP_SECONDS = 120
LOOP_LINE_TIMEOUT = 2 * (LOOP_PROBE_SECONDS + SETUP_SECONDS)
DISCOVERY_TIMEOUT = (len(_expected_skills()) + 1) * PROBE_SECONDS + SETUP_SECONDS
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
# The live runs use the logins the machine already has (#3764): no key or token is put anywhere for them. A key set
# in the environment still reaches the run; none is required.
# - Claude Code keeps the user's HOME and config, where its login lives (on macOS, the keychain under the default
#   config: an isolated config is "Not logged in"); `--setting-sources project,local --strict-mcp-config` cuts the
#   user's settings and MCP servers instead.
# - Codex runs in an isolated CODEX_HOME holding a copy of the user's login.
# - agy keeps HOME, where its login lives (~/.gemini).
PASSTHROUGH_CREDENTIALS = {
    "claude": ("ANTHROPIC_API_KEY",),
    "codex": ("OPENAI_API_KEY",),
    "agy": (),
}
KEEPS_USER_HOME: frozenset[AgentName] = frozenset({"claude", "agy"})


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
            "HOME": os.environ["HOME"] if agent in KEEPS_USER_HOME else str(home),
            # no credential: Claude Code looks its macOS keychain login up under $USER, and fails without it (#3764)
            **({"USER": os.environ["USER"]} if os.environ.get("USER") else {}),
            "CODEX_HOME": str(config / "codex"),
            "FAKE_GH_LOG": str(root / "gh.log"),
            "FAKE_GH_STATE": str(root / "gh-state.json"),
            "FAKE_MISE_LOG": str(root / "mise.log"),
        }
        if agent != "claude":
            environment["CLAUDE_CONFIG_DIR"] = str(config / "claude")
        elif user_config := os.environ.get("CLAUDE_CONFIG_DIR"):
            environment["CLAUDE_CONFIG_DIR"] = (
                user_config  # the user's own config, where their login is
            )
        for variable in PASSTHROUGH_CREDENTIALS[agent]:
            if value := os.environ.get(variable):
                environment[variable] = value
        if agent == "codex" and "OPENAI_API_KEY" not in environment and (login := codex_login()):
            # the isolated CODEX_HOME gets a copy of the user's ChatGPT login, which goes with the run's temp dir
            codex_home = Path(environment["CODEX_HOME"])
            codex_home.mkdir(parents=True, exist_ok=True)
            shutil.copy2(login, codex_home / "auth.json")
            (codex_home / "auth.json").chmod(0o600)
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


def codex_login() -> Path | None:
    """The user's Codex login file: `$CODEX_HOME/auth.json`, else `~/.codex/auth.json`, when it exists."""
    home = os.environ.get("CODEX_HOME")
    login = (Path(home) if home else Path.home() / ".codex") / "auth.json"
    return login if login.is_file() else None


def _command(
    agent: AgentName,
    prompt: str,
    repo: Path,
    *,
    project_instructions: bool = False,
    bare: bool = True,
) -> list[str]:
    """`project_instructions` runs Claude Code without `--bare`, which skips CLAUDE.md auto-discovery, so the session
    reads the fixture's CLAUDE.md, the AGENTS.md it imports and CLAUDE.local.md. `bare=False` drops it too: `--bare`
    authenticates with ANTHROPIC_API_KEY only, never an OAuth token. Codex and agy read AGENTS.md from the working
    directory either way."""
    if agent == "claude":
        return [
            "claude",
            "-p",
            *(("--bare",) if bare and not project_instructions else ()),
            # Claude Code 2.1 refuses `--output-format stream-json` under `--print` without `--verbose`.
            "--verbose",
            # the user's own config holds the login; their settings, hooks and MCP servers stay out of the run
            "--setting-sources",
            "project,local",
            "--strict-mcp-config",
            "--output-format",
            "stream-json",
            "--no-session-persistence",
            "--permission-mode",
            "acceptEdits",
            prompt,
        ]
    if agent == "agy":
        # agy keeps the user's HOME for its login (AgentHarness.create). Measured on agy 1.5.26 in this mode: a write
        # under HOME is refused (the file tool's permission check denies it, and the sandbox stops a shell write),
        # while writes in the system temp dir, where the fixture lives, go through. Auto mode, not plan: plan mode
        # denied the probe's first `ls` and ended the turn before it read the local files.
        return [
            "agy",
            "-p",
            prompt,
            "--output-format",
            "stream-json",
            "--mode",
            "auto",
            "--sandbox",
        ]
    return [
        "codex",
        "exec",
        "--json",
        "--ephemeral",
        "--ignore-user-config",
        "--ignore-rules",
        # The fixture is a fresh temp dir, no git checkout, and codex refuses an untrusted one without this flag. It
        # still sends the dir's AGENTS.md and lists its .agents/skills/ (codex-cli 0.174, checked against a stub API).
        "--skip-git-repo-check",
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
SHELL_SEPARATORS = {"&&", "||", ";", "|", "&", "|&"}


def _shell_tokens(command: str) -> list[str]:
    """`command` split as a POSIX shell splits it, punctuation apart from words: `shlex.split` keeps an attached `;` on
    its word (`SKILL.md;`), so `cat X; cat Y` named no file X (#3764)."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    return list(lexer)


def _command_segments(command: str) -> list[list[str]]:
    tokens = _shell_tokens(command)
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


def _file_markers(path: Path) -> tuple[str, ...]:
    """Lines a read of `path` prints. A SKILL.md's are its description and the first line of its body, if it has one,
    so a grep for the description, as a model may run to pick a skill, is not read as loading it (#3764)."""
    try:
        lines = path.read_text().splitlines()
    except UnicodeDecodeError:
        return ()
    stripped = [line.strip() for line in lines]
    if path.name == "SKILL.md":
        description = next((line for line in stripped if line.startswith("description:")), None)
        closing = [index for index, line in enumerate(stripped) if line == "---"][1:2]
        body = (
            next((line for line in stripped[closing[0] + 1 :] if line), None) if closing else None
        )
        return tuple(line for line in (description, body) if line) if description else ()
    candidates = [
        line
        for line in stripped
        if len(line) >= 12 and line != "---" and not line.startswith(("from ", "import "))
    ]
    longest = max(candidates, key=len, default=None)
    return (longest,) if longest else ()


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
            # only a finished read counts: a started item holds no output yet, and a failed one read nothing
            if event.get("type") != "item.completed" or item.get("exit_code") not in (None, 0):
                continue
            output = item.get("aggregated_output")
            if not isinstance(output, str):
                continue
            for segment in _command_segments(item["command"]):
                if Path(segment[0]).name not in READ_COMMANDS:
                    continue
                for token in segment[1:]:
                    candidate = token.removesuffix(":")
                    file_path = repo / candidate
                    markers = _file_markers(file_path) if file_path.is_file() else ()
                    if (
                        markers
                        and all(marker in output for marker in markers)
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


# agy's tool calls that read a file (agy 1.5.26 names `read_file`; `view_file` is in its tool list too).
AGY_READ_TOOLS = {"read_file", "view_file"}


def _agy_event(event: dict) -> tuple[str | None, dict]:
    """agy's stream-json names each event in `event` and nests its fields under that name:
    `{"event": "step_update", "step_update": {...}}`."""
    kind = event.get("event")
    if not isinstance(kind, str):
        return None, {}
    payload = event.get(kind)
    return kind, payload if isinstance(payload, dict) else {}


def _agy_skill_read(step: dict, repo: Path) -> str | None:
    """The skill a finished read of the fixture's own `.agents/skills/<name>/SKILL.md` loaded. A started step, a
    directory listing, a failed read, or a read of another checkout's or the home's copy loads nothing."""
    if step.get("step_type") != "tool" or step.get("state") != "DONE":
        return None
    info = step.get("tool_info")
    if (
        not isinstance(info, dict)
        or step.get("tool_name") not in AGY_READ_TOOLS
        or info.get("error")
    ):
        return None
    parameters = info.get("parameters")
    raw = parameters.get("Path") if isinstance(parameters, dict) else None
    relative = _relative_evidence(raw, repo) if isinstance(raw, str) else None
    parts = Path(relative).parts if relative else ()
    if len(parts) == 4 and parts[:2] == (".agents", "skills") and parts[3] == "SKILL.md":
        return parts[2]
    return None


def _agy_trace(events: list[dict], repo: Path) -> tuple[list[str], list[str], list[str]]:
    """agy's stream-json is `init`, then `step_update`s (`step_type` `tool`, `agent_response`, ...), then `result`.
    Only a finished read of the fixture's skill file loads it: the response names the path too, so prose never
    counts. The response is the `result`'s, else the deltas."""
    skills: list[str] = []
    paths: list[str] = []
    deltas: list[str] = []
    responses: list[str] = []
    for event in events:
        kind, payload = _agy_event(event)
        if kind == "step_update":
            if skill := _agy_skill_read(payload, repo):
                skills.append(skill)
            elif payload.get("step_type") == "agent_response" and isinstance(
                payload.get("text_delta"), str
            ):
                deltas.append(payload["text_delta"])
        elif kind == "result" and isinstance(payload.get("response"), str):
            responses.append(payload["response"])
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
    timeout: int = PROBE_SECONDS,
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
        _command(
            agent,
            prompt,
            repo,
            project_instructions=project_instructions,
            bare="ANTHROPIC_API_KEY" in harness.environment,
        ),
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
    # Claude Code's login can sit in the keychain, which nothing here can read: a missing one fails the run itself
    # (assert_agent_ran). Codex's is a file, so a missing one fails before any install.
    if agent == "codex" and not os.environ.get("OPENAI_API_KEY") and codex_login() is None:
        pytest.fail(
            f"{flag}=1 but codex is not logged in and credentials are absent: run `codex login`, which writes "
            "$CODEX_HOME/auth.json (else ~/.codex/auth.json)"
        )


def _login_error(text: str) -> bool:
    lowered = text.lower()
    # "Failed to authenticate: OAuth session expired and could not be refreshed" is Claude Code's expired or unreadable
    # login: the machine's login is missing for the run, as the owner's rule reads it (#3764)
    signs = ("not logged in", "login", "authentication", "failed to authenticate", "oauth")
    return any(sign in lowered for sign in signs)


def _run_errors(agent: AgentName, result: AgentResult) -> list[str]:
    """The errors a run reported in its own events: agy's `result` with `status: ERROR`, Claude Code's `result` with
    `is_error`. Codex reports none this way."""
    events = _json_events(result.stdout)
    if agent == "agy":
        return [
            str(payload.get("error") or payload.get("status"))
            for kind, payload in map(_agy_event, events)
            if kind == "result" and payload.get("status") == "ERROR"
        ]
    if agent == "claude":
        return [
            str(event.get("result"))
            for event in events
            if event.get("type") == "result" and event.get("is_error")
        ]
    return []


def assert_agent_ran(agent: AgentName, result: AgentResult) -> None:
    """A run that failed says why, so a missing login reads as one and not as a skill that never loaded: agy and
    Claude Code report it in their `result` event, with or without a non-zero exit, and any harness may print it."""
    errors = _run_errors(agent, result)
    detail = "; ".join(errors) or result.stderr.strip()[-2000:] or result.stdout.strip()[-2000:]
    if any(map(_login_error, errors)) or (result.exit_code != 0 and _login_error(detail)):
        pytest.fail(
            f"{LIVE_FLAGS[agent]}=1 but {agent} is not logged in: run `{agent}` and log in ({detail})"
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
            assert_agent_ran(agent, result)
            assert skill_name in result.activation_skills

        wayfinder = run_agent(agent, _wayfinder_prompt(agent), repo, harness=harness)
        probe_count += 1
        assert_agent_ran(agent, wayfinder)
        assert "wayfinder" in wayfinder.activation_skills
        assert wayfinder.evidence_paths == EVIDENCE_PATHS
        assert all(fact in wayfinder.response_text for fact in WAYFINDER_FACTS)
        assert harness.github_mutations == ()

    require_live_probes(probe_count)


def loop_line(skill_md: Path | None = None) -> str:
    """The loop line SKILL.md quotes: the first `> ` line of its opening, before the step table, the rule
    tests/test_loop_line.py's `skill_line` uses, so it holds whatever the line's wording. It must name the skill, both
    local files and the YAML opt-out (`loop.enabled: false` in the loop config files); a SKILL.md that quotes no line fails saying so rather than testing a line no project
    is told to write."""
    skill_md = skill_md or LOOP_SKILL_SOURCE
    opening = skill_md.read_text().split(LOOP_OPENING_END, 1)[0]
    quoted = next((line for line in opening.splitlines() if line.startswith("> ")), None)
    if quoted is None:
        pytest.fail(
            f"{skill_md} quotes no loop line: its opening has no `> ` line (#3746), so the loop-line probe has no "
            "line to put in AGENTS.md"
        )
    text = quoted.removeprefix("> ").strip()
    expected = (
        f"`{LOOP_SKILL}`",
        *(f"`{name}`" for name in sorted(set(LOCAL_INSTRUCTIONS.values()))),
        f"`{LOOP_OFF_YML}`",
        *(f"`{name}`" for name in LOOP_YML_FILES),
    )
    if missing := [term for term in expected if term not in text]:
        pytest.fail(f"{skill_md}: the loop line names no {', '.join(missing)}: {text!r}")
    return text


def write_loop_fixture(repo: Path, agent: AgentName, line: str, *, opted_out: bool) -> None:
    """The project's AGENTS.md holds only the loop line and CLAUDE.md imports it; an opted-out developer's local
    checkout's `.agents/loop.local.yml` holds `loop.enabled: false`."""
    (repo / "AGENTS.md").write_text(
        f"> {line}\n"
    )  # as SKILL.md quotes it, and this repo's AGENTS.md holds it
    (repo / "CLAUDE.md").write_text("@AGENTS.md\n")
    for name in set(LOCAL_INSTRUCTIONS.values()):
        (repo / name).unlink(missing_ok=True)
    (repo / ".agents" / "loop.local.yml").unlink(missing_ok=True)
    if opted_out:
        (repo / ".agents").mkdir(exist_ok=True)
        (repo / ".agents" / "loop.local.yml").write_text("loop:\n  enabled: false\n")


def _trace_tail(result: AgentResult) -> str:
    return result.stdout.strip()[-6000:]


def exercise_loop_line(agent: AgentName) -> None:
    """Asked for a small change in a project whose AGENTS.md holds the loop line, the harness loads
    `engineering-loop` by name; with `loop.enabled: false` in the checkout's `.agents/loop.local.yml`, it doesn't."""
    _require_live_agent(agent)
    line = loop_line()
    prompt = (PROMPTS / "small-change.txt").read_text()
    for opted_out in (False, True):
        with tempfile.TemporaryDirectory(prefix=f"engineering-{agent}-loop-line-") as temporary:
            repo = install_fixture(Path(temporary)).consumer
            write_loop_fixture(repo, agent, line, opted_out=opted_out)
            harness = AgentHarness.create(agent, Path(temporary) / "agent-harness")
            result = run_agent(
                agent,
                prompt,
                repo,
                harness=harness,
                project_instructions=True,
                timeout=LOOP_PROBE_SECONDS,
            )
            assert_agent_ran(agent, result)
            loaded = LOOP_SKILL in result.activation_skills
            if opted_out:
                assert not loaded, (
                    f"{agent} loaded {LOOP_SKILL} with {LOOP_OFF_YML!r} in .agents/loop.local.yml:\n"
                    f"{_trace_tail(result)}"
                )
            else:
                assert loaded, (
                    f"{agent} did not load {LOOP_SKILL} with the loop line in AGENTS.md; skills it loaded: "
                    f"{result.activation_skills}\n{_trace_tail(result)}"
                )
            assert harness.github_mutations == ()
