"""omnigent_agent.py: `--author` implies the verifier role (#948), `status` dates the latest item (#953), a cloud
session that loses GitHub hands its text on (#957), and the telemetry doc's worst-case wait (#1082)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
from test_omnigent_agent import FakeOmnigent, omnigent_agent

ROOT = Path(__file__).resolve().parents[2]
WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)


@pytest.fixture
def og(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeOmnigent:
    fake = FakeOmnigent()
    fake.harnesses = {"codex": "codex-native", "claude": "claude-native"}
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: fake)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("review the parser\n- Budget: 40 tool calls\n")
    return fake


def start(*extra: str) -> tuple[int, str]:
    report = Path.cwd() / "r.md"
    code = omnigent_agent.main(
        ["start", "auto", "child", "b.md", str(report), "--harness", "codex", *extra]
    )
    return code, str(omnigent_agent.resolve_role("verifier"))


def brief() -> str:
    """The brief `start` wrote beside the report."""
    return (Path.cwd() / "r.md.brief").read_text()


def test_author_without_a_role_starts_a_verifier_and_names_the_role_file(
    og: FakeOmnigent, capsys: pytest.CaptureFixture[str]
) -> None:
    code, role = start("--author", "claude")
    assert code == 0 and role.endswith("verifier.md")
    assert f"--author without --role: a verifier, role file {role}" in capsys.readouterr().err
    assert f"Your role file is {role}" in brief()


def test_a_role_given_beside_author_is_kept_and_no_author_implies_no_role(
    og: FakeOmnigent, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _ = start("--author", "claude", "--role", "worker")
    assert code == 0
    assert "worker.md; read it first" in brief()
    assert start()[0] == 0
    assert "Your role file is" not in brief()
    assert "--author without --role" not in capsys.readouterr().err


def test_status_dates_the_latest_item_before_the_last_message(
    og: FakeOmnigent, capsys: pytest.CaptureFixture[str]
) -> None:
    og.create("claude", "kid")
    og.sessions["k"] = [
        {
            "id": "a",
            "type": "message",
            "role": "assistant",
            "created_at": 1_800_000_000,
            "content": [{"type": "output_text", "text": "usage limit"}],
        },
        {"id": "u", "type": "message", "role": "user", "created_at": 1_800_000_060},
        {"id": "n", "type": "message", "role": "user"},
    ]
    og.info = lambda _s: {"status": "running", "title": "kid"}  # type: ignore[method-assign]
    _, line = omnigent_agent.observe(og, "k", {}, baseline=True)
    head, latest, last = line.splitlines()
    assert head.startswith("k kid: ")
    assert latest == "latest item: 2027-01-15 08:01:00 UTC"
    assert last == "last message: usage limit"


@pytest.mark.parametrize(("lead", "pr"), [(True, None), (False, None), (False, 7)])
def test_a_cloud_session_that_loses_github_has_a_way_to_hand_its_text_on(
    lead: bool, pr: int | None
) -> None:
    brief = omnigent_agent.first_message(True, lead, pr, "/r.md", None, "do X")
    relays = (
        "If GitHub's API stops answering" in brief and "its head SHA and the full issue" in brief
    )
    assert relays == (pr is None)
    assert (omnigent_agent.UNPOSTED in brief) == (pr is not None)
    assert "GitHub's API stops answering" not in omnigent_agent.first_message(
        False, lead, None, "/r.md", None, "do X"
    )


def test_the_telemetry_doc_states_the_worst_case_wait_the_constants_give() -> None:
    skill = ROOT / "omnigent/skills/omnigent-telemetry"
    sys.path.insert(0, str(skill / "scripts"))
    try:
        import omnigent_telemetry
    finally:
        sys.path.remove(str(skill / "scripts"))
    each, waits = omnigent_telemetry.USAGE_SECONDS, omnigent_agent.RETRY_SECONDS
    text = (skill / "SKILL.md").read_text()
    said = re.search(r"about (\d+) min \((\d+) × (\d+) s \+ (\d+) s\)", text)
    assert said and [int(n) for n in said.groups()] == [
        round((each * (len(waits) + 1) + sum(waits)) / 60),
        len(waits) + 1,
        each,
        sum(waits),
    ]
