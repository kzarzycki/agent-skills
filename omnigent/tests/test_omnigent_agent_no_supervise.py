"""#4290: a lead starts and is heard through Omnigent's server alone, and the supervisor's plumbing is gone from
omnigent_agent.py. A start is run through the CLI against a faked Omnigent."""

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    no_sleep,
    this_repo,
    trusted_folders,
)

omnigent_agent = base.omnigent_agent
SCRIPT = Path(omnigent_agent.__file__)
LEAD = SCRIPT.parents[4] / "loop/skills/engineering-loop/lead.md"


class Heard(base.FakeOmnigent):
    """Records who is subscribed to whom."""

    def __init__(self) -> None:
        super().__init__()
        self.heard: list[tuple[str, str]] = []

    def subscribe(self, subscriber: str, sid: str) -> None:
        self.heard.append((subscriber, sid))


def start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *flags: str) -> tuple[int, Heard]:
    og = Heard()
    og.sessions["me"] = []
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *_: og)
    monkeypatch.setenv("OMNIGENT_SESSION_ID", "me")
    monkeypatch.chdir(tmp_path)
    args = ["start", "claude", "t", "do X", str(tmp_path / "r.md"), *flags]
    return omnigent_agent.main(args), og


def test_a_lead_starts_with_no_registry_and_its_starter_is_subscribed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OMNIGENT_SUPERVISE_REGISTRY", raising=False)
    code, og = start(tmp_path, monkeypatch, "--top-level", "--role", str(LEAD))
    assert code == 0 and og.heard == [("me", "s1")]
    assert og.directs == {"s1": False}  # a lead nobody drives denies instead of prompting (#3358)


def test_a_registry_left_in_the_environment_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = tmp_path / "leads.registry"
    monkeypatch.setenv("OMNIGENT_SUPERVISE_REGISTRY", str(registry))
    code, og = start(tmp_path, monkeypatch, "--top-level", "--role", str(LEAD))
    assert code == 0 and og.heard == [("me", "s1")] and not registry.exists()


def test_a_direct_lead_may_prompt_and_subscribes_nobody(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, og = start(tmp_path, monkeypatch, "--top-level", "--direct")
    assert code == 0 and og.heard == [] and og.directs == {"s1": True}
    code, og = start(tmp_path, monkeypatch, "--direct")
    assert code == 1 and "--direct needs --top-level" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["supervise", "wait-on", "end-on", "handback", "direct"])
def test_a_retired_command_is_refused(command: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stopped:
        omnigent_agent.main([command])
    assert stopped.value.code == 2 and "invalid choice" in capsys.readouterr().err


@pytest.mark.parametrize("flag", ["--registry", "--after", "--leads", "--no-heartbeat-check"])
def test_a_retired_start_flag_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flag: str
) -> None:
    with pytest.raises(SystemExit) as stopped:
        start(tmp_path, monkeypatch, "--top-level", flag, "x")
    assert stopped.value.code == 2


def test_the_plumbing_is_gone_from_the_source() -> None:
    text = SCRIPT.read_text()
    for gone in (
        "supervise_registry",
        "session_field_round",
        "OMNIGENT_SUPERVISE_REGISTRY",
        "OMNIGENT_SESSION_LINK",
        "READY FOR VERIFIER",
        "Waits:",
        "Handback:",
    ):
        assert gone not in text, gone


def test_a_cloud_leads_brief_starts_its_own_verifier_and_a_host_leads_does_not() -> None:
    def brief(cloud: bool, top_level: bool = True) -> str:
        return omnigent_agent.first_message(cloud, top_level, None, "r.md", None, "do X")

    line = omnigent_agent.CLOUD_LEAD_VERIFIER
    for tool in ("sys_session_create", "required_capabilities", "subscribe: true", "sys_pr_watch"):
        assert tool in line
    assert brief(True).count(line) == 1
    assert line not in brief(False)
    assert line not in brief(True, top_level=False)  # a cloud worker is no lead
