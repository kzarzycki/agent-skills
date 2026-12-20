# ruff: noqa: F811
"""#4393: a `claude-cloud-run` that records a gate never asks its session to judge a forge write. The brief of a
recording run says the command pushes its own record and that push is asked for, where every other run's brief says
"push nothing"; and once the run reports exit 0, the caller reads the forge for the record itself, saying when it is
not there, since the session reporting a pass is not the record."""

from pathlib import Path

import pytest
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    no_model,
    no_sleep,
    omnigent_agent,
    this_repo,
    trusted_folders,
)
from test_omnigent_claude_cloud_run import (  # noqa: F401  (the checkout fixture applies here by name)
    checkout,
    cloud,
    cloud_run,
    git,
)

WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)

RECORDING = "uv run gatekeeper.py affected-tests --record"


def record_on_remote(checkout: Path, ref: str) -> None:
    """Push a record of HEAD's tree to the checkout's origin under ``ref`` (``{tree}`` filled in)."""
    tree = git("rev-parse", "HEAD^{tree}", cwd=checkout)
    git("push", "-q", "origin", f"HEAD:{ref.format(tree=tree)}", cwd=checkout)


@pytest.mark.parametrize("command", [RECORDING, "uv run gatekeeper.py record checks 5"])
def test_a_recording_runs_brief_asks_for_the_records_push_and_never_says_push_nothing(
    command: str,
) -> None:
    brief = omnigent_agent.cloud_run_brief(command, "main", "a" * 40)
    assert omnigent_agent.CLOUD_RUN_RECORD_PUSHES in brief
    assert omnigent_agent.CLOUD_RUN_PUSHES not in brief
    assert "push nothing yourself" in brief and "needs no confirmation" in brief


def test_a_run_that_records_nothing_keeps_push_nothing() -> None:
    brief = omnigent_agent.cloud_run_brief("uv run pytest -q", "main", "a" * 40)
    assert omnigent_agent.CLOUD_RUN_PUSHES in brief
    assert omnigent_agent.CLOUD_RUN_RECORD_PUSHES not in brief


def test_the_recording_brief_reaches_the_session(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = cloud(monkeypatch, "REPORT\nEXIT: 1")
    assert cloud_run(checkout, RECORDING) == 1
    sent = omnigent_agent.text_of(og.sessions["s0"][1])
    assert "pushes its own gate record" in sent and "push nothing:" not in sent


def test_a_recording_run_that_exits_0_with_no_record_on_the_forge_warns_and_keeps_its_code(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cloud(monkeypatch, "REPORT\nEXIT: 0")
    assert cloud_run(checkout, RECORDING) == 0
    head = git("rev-parse", "HEAD", cwd=checkout)
    warned = [line for line in capsys.readouterr().err.splitlines() if "no gate record" in line]
    assert len(warned) == 1 and head[:12] in warned[0]


@pytest.mark.parametrize(
    "ref", ["refs/loop/gate/{tree}-0123456789ab", "refs/heads/loop-gate/{tree}-0123456789ab"]
)
def test_a_record_on_the_forge_under_either_name_is_found_and_nothing_is_said(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], ref: str
) -> None:
    cloud(monkeypatch, "REPORT\nEXIT: 0")
    record_on_remote(checkout, ref)
    assert cloud_run(checkout, RECORDING) == 0
    assert "gate record" not in capsys.readouterr().err


def test_a_record_of_another_tree_is_not_this_heads(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cloud(monkeypatch, "REPORT\nEXIT: 0")
    git("push", "-q", "origin", f"HEAD:refs/loop/gate/{'f' * 40}-0123456789ab", cwd=checkout)
    assert cloud_run(checkout, RECORDING) == 0
    assert "no gate record" in capsys.readouterr().err


def test_a_failed_or_non_recording_run_reads_no_records(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    read: list[tuple] = []
    monkeypatch.setattr(omnigent_agent, "cloud_run_recorded", lambda *a: read.append(a) or False)
    cloud(monkeypatch, "REPORT\nEXIT: 2")
    assert cloud_run(checkout, RECORDING) == 2
    cloud(monkeypatch, "REPORT\nEXIT: 0")
    assert cloud_run(checkout, "uv run pytest -q") == 0
    assert read == [] and "gate record" not in capsys.readouterr().err


def test_an_unreadable_forge_or_head_is_unknown_not_missing(checkout: Path) -> None:
    head = git("rev-parse", "HEAD", cwd=checkout)
    assert omnigent_agent.cloud_run_recorded(checkout, "origin", head) is False
    assert (
        omnigent_agent.cloud_run_recorded(checkout, "origin", "0" * 40) is None
    )  # no such commit here
    git("remote", "set-url", "origin", str(checkout.parent / "gone.git"), cwd=checkout)
    assert omnigent_agent.cloud_run_recorded(checkout, "origin", head) is None


def test_an_unknown_record_says_it_is_unchecked(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cloud(monkeypatch, "REPORT\nEXIT: 0")
    monkeypatch.setattr(omnigent_agent, "cloud_run_recorded", lambda *a: None)
    assert cloud_run(checkout, RECORDING) == 0
    assert "unchecked" in capsys.readouterr().err
