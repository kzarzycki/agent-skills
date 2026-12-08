"""Where a live run takes its credentials from, without a harness: Claude Code's API key or OAuth token, Codex's API
key or a copy of the user's login, a clear failure naming both when neither is there, and no secret value in a
failure message (#3764). Also the per-test limits that let a live probe outlast the repo-wide test timeout."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from engineering.tests.e2e import test_live_agy, test_live_claude, test_live_codex
from engineering.tests.e2e.live_contract import (
    DISCOVERY_TIMEOUT,
    LOOP_LINE_TIMEOUT,
    LOOP_PROBE_SECONDS,
    PROBE_SECONDS,
    AgentHarness,
    _command,
    _require_live_agent,
    run_agent,
)

SECRET = "fixture-secret-value"
CREDENTIALS = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY")


@pytest.fixture
def no_credentials(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """No credential in the environment and an empty CODEX_HOME; returns that CODEX_HOME."""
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


def test_claude_with_an_api_key_runs_bare(
    no_credentials: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)

    _require_live_agent("claude")
    harness = AgentHarness.create("claude", tmp_path / "run")

    assert harness.environment["ANTHROPIC_API_KEY"] == SECRET
    assert "--bare" in _claude_command(harness, tmp_path)


def test_claude_with_an_oauth_token_passes_it_and_runs_without_bare(
    no_credentials: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--bare` authenticates with ANTHROPIC_API_KEY only, so a token-only run drops it."""
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", SECRET)

    _require_live_agent("claude")
    harness = AgentHarness.create("claude", tmp_path / "run")

    assert harness.environment["CLAUDE_CODE_OAUTH_TOKEN"] == SECRET
    assert "ANTHROPIC_API_KEY" not in harness.environment
    assert "--bare" not in _claude_command(harness, tmp_path)


def test_claude_without_key_or_token_fails_naming_both(no_credentials: Path) -> None:
    with pytest.raises(pytest.fail.Exception) as failed:
        _require_live_agent("claude")

    message = str(failed.value)
    assert "CLAUDE_CODE_E2E=1 but credentials are absent" in message
    assert "ANTHROPIC_API_KEY" in message and "CLAUDE_CODE_OAUTH_TOKEN" in message


def test_codex_with_an_api_key_copies_no_login(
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


def test_codex_without_key_or_login_fails_naming_both(no_credentials: Path) -> None:
    with pytest.raises(pytest.fail.Exception) as failed:
        _require_live_agent("codex")

    message = str(failed.value)
    assert "CODEX_E2E=1 but credentials are absent" in message
    assert "OPENAI_API_KEY" in message and "auth.json" in message


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_a_credential_failure_prints_no_secret(
    agent: str, no_credentials: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A secret under a name the run doesn't read never reaches the failure message."""
    other = {"claude": "OPENAI_API_KEY", "codex": "ANTHROPIC_API_KEY"}[agent]
    monkeypatch.setenv(other, SECRET)

    with pytest.raises(pytest.fail.Exception) as failed:
        _require_live_agent(agent)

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
@pytest.mark.parametrize(
    ("credential", "bare"), [("ANTHROPIC_API_KEY", True), ("CLAUDE_CODE_OAUTH_TOKEN", False)]
)
def test_run_agent_runs_claude_bare_only_with_an_api_key(
    credential: str,
    bare: bool,
    no_credentials: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir = tmp_path / "agent-bin"
    bin_dir.mkdir()
    claude = bin_dir / "claude"
    claude.write_text(f"#!{sys.executable}\nimport sys\nprint(sys.argv[1:])\n")
    claude.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    monkeypatch.setenv(credential, SECRET)
    repo = tmp_path / "repository"
    repo.mkdir()

    result = run_agent("claude", "fixture prompt", repo)

    assert result.exit_code == 0
    assert ("'--bare'" in result.stdout) is bare
