"""omnigent_agent.py wait-for: a code-mode session, like a claude-cloud one, is not re-invoked when a
background run ends after its turn, so the end tells it through $LOOP_NOTIFY even with no --notify (#3453)."""

import os
from pathlib import Path

import pytest
import test_omnigent_agent as base

omnigent_agent = base.omnigent_agent


class Server:
    """A server whose one session is run by ``agent``, whose harness is ``harness``."""

    def __init__(self, agent: str, harness: str = "acp:claude") -> None:
        self.agent, self.harness_name = agent, harness

    def info(self, sid: str) -> dict:
        return {"agent_name": self.agent}

    def harness(self, name: str) -> str:
        return self.harness_name


def done_log(tmp_path: Path) -> Path:
    log = tmp_path / "run.log"
    log.write_text("12 passed\nexit 0\n")
    return log


def inside(monkeypatch: pytest.MonkeyPatch, agent: str, harness: str = "acp:claude") -> None:
    monkeypatch.setenv("OMNIGENT_SESSION_ID", "s1")
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: Server(agent, harness))


@pytest.mark.parametrize("agent", ["code-mode", "Code-Mode", "work-code-mode"])
def test_a_code_mode_session_is_told_without_notify(
    agent: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = base.notify_stub(tmp_path, monkeypatch)
    inside(monkeypatch, agent)
    assert omnigent_agent.main(["wait-for", "--log", str(done_log(tmp_path))]) == 0
    assert calls.read_text().startswith("exit 0")


def test_a_cloud_session_is_told_without_notify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = base.notify_stub(tmp_path, monkeypatch)
    inside(monkeypatch, "claude-cloud", omnigent_agent.CLOUD_HARNESS)
    assert omnigent_agent.main(["wait-for", "--log", str(done_log(tmp_path))]) == 0
    assert calls.read_text().startswith("exit 0")


def test_an_ordinary_session_is_not_told_without_notify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = base.notify_stub(tmp_path, monkeypatch)
    inside(monkeypatch, "claude")
    assert omnigent_agent.main(["wait-for", "--log", str(done_log(tmp_path))]) == 0
    assert not calls.exists()


def test_notify_tells_a_code_mode_session_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = base.notify_stub(tmp_path, monkeypatch)
    inside(monkeypatch, "code-mode")
    argv = ["wait-for", "--log", str(done_log(tmp_path)), "--notify"]
    assert omnigent_agent.main(argv) == 0
    assert calls.read_text().count("exit 0") == 1  # one call, its outcome two lines


def test_a_code_mode_session_with_no_loop_notify_tells_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no $LOOP_NOTIFY the outcome is relayed to the session the run is in (#3872)."""
    monkeypatch.delenv("LOOP_NOTIFY", raising=False)
    inside(monkeypatch, "code-mode")
    ran: list[list[str]] = []
    monkeypatch.setattr(
        omnigent_agent.subprocess,
        "run",
        lambda cmd, check: ran.append(cmd) or type("R", (), {"returncode": 0})(),
    )
    assert omnigent_agent.main(["wait-for", "--log", str(done_log(tmp_path))]) == 0
    assert [cmd[2:6] for cmd in ran] == [
        ["relay", "--from", "gate", os.environ["OMNIGENT_SESSION_ID"]]
    ]


def test_no_session_or_no_server_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = base.notify_stub(tmp_path, monkeypatch)
    monkeypatch.delenv("OMNIGENT_SESSION_ID", raising=False)
    monkeypatch.delenv("OMNIGENT_TERMINAL_LAUNCH_SESSION_ID", raising=False)
    monkeypatch.setattr(omnigent_agent, "parent_id", lambda: "")

    assert omnigent_agent.main(["wait-for", "--log", str(done_log(tmp_path))]) == 0
    assert not calls.exists()
    monkeypatch.setenv("OMNIGENT_SESSION_ID", "s1")

    def down(*a: object) -> None:
        raise omnigent_agent.Fail("no server")

    monkeypatch.setattr(omnigent_agent, "Omnigent", down)
    assert omnigent_agent.main(["wait-for", "--log", str(done_log(tmp_path))]) == 0
    assert not calls.exists()
    assert "warning" not in capsys.readouterr().err
