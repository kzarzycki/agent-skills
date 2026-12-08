"""`--notify` with no $LOOP_NOTIFY tells the session the run is in, as Omnigent names it to its shells: nothing sets
$LOOP_NOTIFY in a session `start` launches, and a silent no-op left a verifier's detached runs unwoken (#3872)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "skills" / "omnigent-agents" / "scripts")
)
import omnigent_agent


def ran(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    calls: list[list[str]] = []
    monkeypatch.setattr(
        omnigent_agent.subprocess,
        "run",
        lambda cmd, check: calls.append(cmd) or type("R", (), {"returncode": 0})(),
    )
    return calls


@pytest.mark.parametrize("var", ["OMNIGENT_SESSION_ID", "OMNIGENT_TERMINAL_LAUNCH_SESSION_ID"])
def test_notify_with_no_loop_notify_relays_to_the_session_it_runs_in(
    monkeypatch: pytest.MonkeyPatch, var: str
) -> None:
    calls = ran(monkeypatch)
    monkeypatch.setenv(var, "sess-1")
    omnigent_agent.notify("exit 0: done")
    assert calls == [
        [
            sys.executable,
            str(Path(omnigent_agent.__file__).resolve()),
            "relay",
            "--from",
            "gate",
            "sess-1",
            "exit 0: done",
        ]
    ]


def test_loop_notify_wins_over_the_own_session(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = ran(monkeypatch)
    monkeypatch.setenv("OMNIGENT_SESSION_ID", "sess-1")
    monkeypatch.setenv("LOOP_NOTIFY", "tell lead-1")
    omnigent_agent.notify("exit 3: red")
    assert calls == [["tell", "lead-1", "exit 3: red"]]


def test_outside_a_session_nothing_is_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = ran(monkeypatch)
    monkeypatch.setattr(
        omnigent_agent, "parent_id", lambda: "primary-1"
    )  # never the primary, which started no run
    omnigent_agent.notify("exit 0: done")
    assert calls == []
