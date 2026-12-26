"""#4755: the loop's own workflow keys live in .agents/loop.yml's `workflow:` (the checkout's loop.local.yml over it),
which loop.py reads itself; the policy holds none of them (the gatekeeper refuses each, naming its place here)."""

from __future__ import annotations

from pathlib import Path

import pytest
from approvals_harness import approvals
from test_loop import loop


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / ".agents").mkdir()
    monkeypatch.setattr(
        loop, "gatekeeper", approvals
    )  # one gatekeeper module, as loop_claims binds it
    monkeypatch.setattr(approvals, "toplevel", lambda: tmp_path)
    return tmp_path


def test_the_loop_config_asks_for_a_session(checkout: Path) -> None:
    assert loop.session_opted_in() is False
    (checkout / ".agents" / "loop.yml").write_text("workflow:\n  session_required: true\n")
    assert loop.session_opted_in() is True


def test_the_recorded_field_id_is_the_loop_configs(checkout: Path) -> None:
    assert loop.recorded_session_field() is None
    (checkout / ".agents" / "loop.yml").write_text("workflow:\n  session_field_id: 8\n")
    assert loop.recorded_session_field() == 8


def test_the_checkouts_own_file_wins_over_the_repos(checkout: Path) -> None:
    (checkout / ".agents" / "loop.yml").write_text(
        "workflow:\n  session_required: true\n  session_field_id: 8\n"
    )
    (checkout / ".agents" / "loop.local.yml").write_text("workflow:\n  session_required: false\n")
    assert loop.workflow() == {"session_required": False, "session_field_id": 8}
    assert loop.session_opted_in() is False


def test_an_unreadable_loop_config_sets_nothing(checkout: Path) -> None:
    (checkout / ".agents" / "loop.yml").write_text("workflow: [not a map\n")
    assert loop.workflow() == {}
    assert loop.session_opted_in() is False
