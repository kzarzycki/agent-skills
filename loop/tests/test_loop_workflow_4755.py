"""#4755: the loop's own workflow keys live in .agents/loop.yml's `workflow:` (the checkout's loop.local.yml over it),
which loop.py reads itself; the policy's legacy `loop.session_required` and `loop.session_field_id` are read only
where the loop config leaves a key unset, for one release."""

from __future__ import annotations

from pathlib import Path

import pytest
from approvals_harness import approvals
from test_loop import loop

LEGACY = approvals.Policy("loop:\n  session_required: true\n  session_field_id: 3\n")


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / ".agents").mkdir()
    monkeypatch.setattr(
        loop, "gatekeeper", approvals
    )  # one gatekeeper module, as loop_claims binds it
    monkeypatch.setattr(approvals, "toplevel", lambda: tmp_path)
    monkeypatch.setattr(
        approvals, "project", lambda: (None, approvals.Policy("spec:\n  auto: true\n"))
    )
    return tmp_path


def test_the_loop_config_asks_for_a_session_without_the_policy(checkout: Path) -> None:
    assert loop.session_opted_in(None) is False
    (checkout / ".agents" / "loop.yml").write_text("workflow:\n  session_required: true\n")
    assert loop.session_opted_in(None) is True


def test_the_loop_config_wins_over_the_policys_legacy_keys(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert loop.session_opted_in(LEGACY) is True  # nothing in the loop config: the legacy key holds
    monkeypatch.setattr(approvals, "project", lambda: (None, LEGACY))
    assert loop.recorded_session_field() == 3
    (checkout / ".agents" / "loop.yml").write_text(
        "workflow:\n  session_required: false\n  session_field_id: 8\n"
    )
    assert loop.session_opted_in(LEGACY) is False
    assert loop.recorded_session_field() == 8


def test_the_checkouts_own_file_wins_over_the_repos(checkout: Path) -> None:
    (checkout / ".agents" / "loop.yml").write_text(
        "workflow:\n  session_required: true\n  session_field_id: 8\n"
    )
    (checkout / ".agents" / "loop.local.yml").write_text("workflow:\n  session_required: false\n")
    assert loop.workflow() == {"session_required": False, "session_field_id": 8}
    assert loop.session_opted_in(None) is False


def test_an_unreadable_loop_config_sets_nothing(checkout: Path) -> None:
    (checkout / ".agents" / "loop.yml").write_text("workflow: [not a map\n")
    assert loop.workflow() == {}
    assert loop.session_opted_in(LEGACY) is True
