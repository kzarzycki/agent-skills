"""#5158: ``start`` subscribes its caller to the child it starts, through the CLI against a faked Omnigent."""

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    no_sleep,
    this_repo,
    trusted_folders,
)

omnigent_agent = base.omnigent_agent
IDS = (
    "OMNIGENT_SESSION_ID",
    "OMNIGENT_TERMINAL_LAUNCH_SESSION_ID",
    "OMNIGENT_RUNNER_PRIMARY_SESSION_ID",
)


def start(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *flags: str,
    me: str = "worker",
    fail: bool = False,
) -> tuple[int, base.FakeOmnigent]:
    """``start`` from ``me``, a session under the primary ``lead``; no session at all when ``me`` is empty."""
    for name in IDS:
        monkeypatch.delenv(name, raising=False)
    if me:
        monkeypatch.setenv("OMNIGENT_SESSION_ID", me)
        monkeypatch.setenv("OMNIGENT_RUNNER_PRIMARY_SESSION_ID", "lead")
    og = base.FakeOmnigent()
    if fail:
        og.fail.add("subscribe")
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *_: og)
    monkeypatch.chdir(tmp_path)
    return omnigent_agent.main(["start", "claude", "t", "do X", str(tmp_path / "r.md"), *flags]), og


def test_a_sub_agent_caller_is_subscribed_to_its_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, og = start(tmp_path, monkeypatch)
    assert code == 0 and og.subscriptions == [("worker", "s0")]


def test_the_childs_parent_is_not_subscribed_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, og = start(tmp_path, monkeypatch, me="lead")
    assert code == 0 and og.subscriptions == []


@pytest.mark.parametrize("flags", [("--no-subscribe",), ("--top-level", "--no-subscribe")])
def test_no_subscribe_opts_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flags: tuple[str, ...]
) -> None:
    code, og = start(tmp_path, monkeypatch, *flags)
    assert code == 0 and og.subscriptions == []


def test_with_no_caller_session_nothing_happens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, og = start(tmp_path, monkeypatch, me="")
    assert code == 0 and og.subscriptions == []
    assert "not subscribed" not in capsys.readouterr().err


def test_a_failed_subscribe_warns_and_the_child_still_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, og = start(tmp_path, monkeypatch, fail=True)
    assert code == 0 and "s0" in og.sessions and og.archived == []
    assert "not subscribed to s0" in capsys.readouterr().err
