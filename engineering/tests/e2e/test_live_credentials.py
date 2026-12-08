"""The live runs use the logins the machine already has and put no key or token anywhere (#3764): Claude Code keeps
the user's HOME and config, where its login lives, and cuts their settings and MCP servers instead; Codex runs on a
copy of the user's login; a key set in the environment still works; a missing login fails saying to log in, with no
secret value in the message. Also the per-test limits that let a live probe outlast the repo-wide test timeout."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from engineering.tests.e2e import live_contract, test_live_agy, test_live_claude, test_live_codex
from engineering.tests.e2e.live_contract import (
    DISCOVERY_TIMEOUT,
    LOOP_LINE_TIMEOUT,
    LOOP_PROBE_SECONDS,
    PROBE_SECONDS,
    AgentHarness,
    AgentResult,
    _command,
    _require_live_agent,
    assert_agent_ran,
    run_agent,
)

SECRET = "fixture-secret-value"
CREDENTIALS = (
    "ANTHROPIC_API_KEY",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "OPENAI_API_KEY",
    "CLAUDE_CONFIG_DIR",
)


@pytest.fixture
def no_credentials(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """No key, token or config override in the environment and an empty CODEX_HOME; returns that CODEX_HOME."""
    for variable in CREDENTIALS:
        monkeypatch.delenv(variable, raising=False)
    codex_home = tmp_path / "codex-home"
    codex_home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setenv("CLAUDE_CODE_E2E", "1")
    monkeypatch.setenv("CODEX_E2E", "1")
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    return codex_home


def _claude_command(harness: AgentHarness, tmp_path: Path) -> list[str]:
    return _command("claude", "p", tmp_path, bare="ANTHROPIC_API_KEY" in harness.environment)


def test_claude_needs_no_key_and_runs_on_the_users_own_login(
    no_credentials: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "user-home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", SECRET)

    _require_live_agent("claude")
    harness = AgentHarness.create("claude", tmp_path / "run")
    command = _claude_command(harness, tmp_path)

    assert harness.environment["HOME"] == str(home)
    assert "CLAUDE_CONFIG_DIR" not in harness.environment
    assert SECRET not in harness.environment.values()
    assert "--bare" not in command
    assert command[command.index("--setting-sources") + 1] == "project,local"
    assert "--strict-mcp-config" in command


def test_claude_keeps_the_users_own_config_dir(
    no_credentials: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "user-config"))

    harness = AgentHarness.create("claude", tmp_path / "run")

    assert harness.environment["CLAUDE_CONFIG_DIR"] == str(tmp_path / "user-config")


def test_claude_with_an_api_key_set_runs_bare_on_it(
    no_credentials: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)

    _require_live_agent("claude")
    harness = AgentHarness.create("claude", tmp_path / "run")

    assert harness.environment["ANTHROPIC_API_KEY"] == SECRET
    assert "--bare" in _claude_command(harness, tmp_path)


@pytest.mark.parametrize(
    "event",
    [
        {"type": "result", "is_error": True, "result": "Not logged in · Please run /login"},
        {"type": "result", "is_error": True, "result": "Invalid API key · Please run /login"},
    ],
)
def test_claude_without_a_login_fails_saying_to_log_in(event: dict) -> None:
    result = AgentResult(1, json.dumps(event), "", (), (), "")

    with pytest.raises(
        pytest.fail.Exception, match=r"claude is not logged in: run `claude` and log in"
    ):
        assert_agent_ran("claude", result)


def test_claude_error_result_fails_even_on_exit_zero() -> None:
    event = {"type": "result", "is_error": True, "result": "Reached max turns"}

    with pytest.raises(pytest.fail.Exception, match="claude exited 0: Reached max turns"):
        assert_agent_ran("claude", AgentResult(0, json.dumps(event), "", (), (), ""))


def test_claude_successful_run_passes() -> None:
    event = {"type": "result", "is_error": False, "result": "Done."}

    assert_agent_ran("claude", AgentResult(0, json.dumps(event), "", (), (), ""))


def test_codex_with_an_api_key_set_copies_no_login(
    no_credentials: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (no_credentials / "auth.json").write_text(f'{{"token": "{SECRET}"}}')
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)

    _require_live_agent("codex")
    harness = AgentHarness.create("codex", tmp_path / "run")

    assert harness.environment["OPENAI_API_KEY"] == SECRET
    assert not (Path(harness.environment["CODEX_HOME"]) / "auth.json").exists()


def test_codex_without_a_key_runs_on_a_copy_of_the_login(
    no_credentials: Path, tmp_path: Path
) -> None:
    login = no_credentials / "auth.json"
    login.write_text(f'{{"token": "{SECRET}"}}')

    _require_live_agent("codex")
    harness = AgentHarness.create("codex", tmp_path / "run")

    copy = Path(harness.environment["CODEX_HOME"]) / "auth.json"
    assert copy != login
    assert copy.read_text() == login.read_text()
    assert copy.stat().st_mode & 0o777 == 0o600
    assert copy.is_relative_to(tmp_path / "run")
    assert "OPENAI_API_KEY" not in harness.environment


def test_codex_login_falls_back_to_the_home_login(
    no_credentials: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    (home / ".codex").mkdir(parents=True)
    (home / ".codex" / "auth.json").write_text(f'{{"token": "{SECRET}"}}')
    monkeypatch.delenv("CODEX_HOME")
    monkeypatch.setenv("HOME", str(home))

    _require_live_agent("codex")
    harness = AgentHarness.create("codex", tmp_path / "run")

    assert (Path(harness.environment["CODEX_HOME"]) / "auth.json").read_text() == (
        home / ".codex" / "auth.json"
    ).read_text()


def test_codex_without_a_login_fails_saying_to_log_in(no_credentials: Path) -> None:
    with pytest.raises(pytest.fail.Exception) as failed:
        _require_live_agent("codex")

    message = str(failed.value)
    assert "CODEX_E2E=1 but codex is not logged in" in message
    assert "`codex login`" in message and "auth.json" in message


def test_a_login_failure_prints_no_secret(
    no_credentials: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A secret under a name the run doesn't read never reaches the failure message."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)

    with pytest.raises(pytest.fail.Exception) as failed:
        _require_live_agent("codex")

    assert SECRET not in str(failed.value)


def _timeout(test: object) -> float:
    marks = [mark for mark in getattr(test, "pytestmark", []) if mark.name == "timeout"]
    assert marks, f"{test} sets no timeout"
    return marks[0].args[0]


@pytest.mark.parametrize(
    "test",
    [
        test_live_claude.test_claude_loads_engineering_loop_by_the_agents_md_line,
        test_live_codex.test_codex_loads_engineering_loop_by_the_agents_md_line,
        test_live_agy.test_agy_loads_engineering_loop_by_the_agents_md_line,
    ],
)
def test_loop_line_tests_outlast_their_two_probes(test: object) -> None:
    assert _timeout(test) == LOOP_LINE_TIMEOUT > 2 * LOOP_PROBE_SECONDS


@pytest.mark.parametrize(
    "test",
    [
        test_live_claude.test_claude_engineering_pack_conformance,
        test_live_codex.test_codex_engineering_pack_conformance,
    ],
)
def test_discovery_tests_outlast_a_probe_per_skill(test: object) -> None:
    assert _timeout(test) == DISCOVERY_TIMEOUT > 2 * PROBE_SECONDS


@pytest.mark.slow  # starts a stub claude through run_agent, a real subprocess (#3764)
@pytest.mark.parametrize(("key", "bare"), [(True, True), (False, False)])
def test_run_agent_runs_claude_bare_only_with_an_api_key(
    key: bool, bare: bool, no_credentials: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_dir = tmp_path / "agent-bin"
    bin_dir.mkdir()
    claude = bin_dir / "claude"
    claude.write_text(f"#!{sys.executable}\nimport sys\nprint(sys.argv[1:])\n")
    claude.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    if key:
        monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    repo = tmp_path / "repository"
    repo.mkdir()

    result = run_agent("claude", "fixture prompt", repo)

    assert result.exit_code == 0
    assert ("'--bare'" in result.stdout) is bare


def test_a_discovery_probe_without_a_login_fails_saying_to_log_in(
    no_credentials: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The per-skill discovery probes report a failed run as the loop-line probe does."""
    fixture = SimpleNamespace(consumer=tmp_path, expected_skills={"wayfinder"})
    not_logged_in = json.dumps(
        {"type": "result", "is_error": True, "result": "Not logged in · Please run /login"}
    )
    monkeypatch.setattr(live_contract, "install_fixture", lambda _: fixture)
    monkeypatch.setattr(
        live_contract, "run_agent", lambda *_, **__: AgentResult(1, not_logged_in, "", (), (), "")
    )

    with pytest.raises(
        pytest.fail.Exception, match="claude is not logged in: run `claude` and log in"
    ):
        live_contract.exercise_live_agent("claude")


def test_codex_runs_in_the_fixture_though_it_is_no_git_checkout(tmp_path: Path) -> None:
    """codex exits 1 in a fresh non-git dir ("Not inside a trusted directory") without --skip-git-repo-check; with it,
    it still sends the dir's AGENTS.md, which is what the loop-line probe proves."""
    command = _command("codex", "p", tmp_path)

    assert "--skip-git-repo-check" in command
    assert command[command.index("--cd") + 1] == str(tmp_path)


@pytest.mark.parametrize("agent", ["claude", "codex", "agy"])
def test_the_run_keeps_user_for_the_keychain_login(
    agent: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Claude Code looks its macOS keychain login up under $USER: without it, "OAuth session expired" (#3764)."""
    monkeypatch.setenv("USER", "fixture-user")

    assert AgentHarness.create(agent, tmp_path / "run").environment["USER"] == "fixture-user"


def test_the_run_sets_no_user_when_the_caller_has_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("USER", raising=False)

    assert "USER" not in AgentHarness.create("claude", tmp_path / "run").environment


@pytest.mark.parametrize(
    "message",
    [
        "Failed to authenticate: OAuth session expired and could not be refreshed",
        "OAuth token has expired",
    ],
)
def test_an_expired_or_unreadable_claude_login_reads_as_not_logged_in(message: str) -> None:
    event = {"type": "result", "is_error": True, "result": message}

    with pytest.raises(
        pytest.fail.Exception, match="claude is not logged in: run `claude` and log in"
    ):
        assert_agent_ran("claude", AgentResult(1, json.dumps(event), "", (), (), ""))
