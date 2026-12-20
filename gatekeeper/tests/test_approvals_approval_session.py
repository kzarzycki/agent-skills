"""gatekeeper.py: a spec approval names no chat link, whether the shell holds one or not (#4679): the record is the approver's go,
the same whoever's shell runs `approve`. The supervisor's build watch leaves a lead's own issue to it by the lead's
claim, which engineering-loop's `loop.py claim` writes with the session (#3970)."""

from __future__ import annotations

import pytest
from approvals_harness import approvals, writers  # noqa: F401
from test_approvals_withdraw_spec_3639 import _issue_state, _wire_issue_store

pytestmark = pytest.mark.usefixtures("writers")
LINK = "https://runner.example/c/" + "a" * 32


def approve(monkeypatch: pytest.MonkeyPatch, link: str | None) -> str:
    state = _issue_state(1, body="## Problem\nx", labels=["kind:bug", "area:web", "needs-owner"])
    _wire_issue_store(monkeypatch, state)
    if link:
        monkeypatch.setenv("LOOP_SESSION_URL", link)
    assert approvals.main(["approve", "spec", "1"]) == 0
    [record] = [c["body"] for c in state["comments"]["nodes"]]
    return record


@pytest.mark.parametrize("link", [LINK, None], ids=["with-a-link", "without"])
def test_an_approval_names_no_session(monkeypatch: pytest.MonkeyPatch, link: str | None) -> None:
    record = approve(monkeypatch, link)
    assert record.startswith("Approved: spec")
    assert "Session:" not in record and "/c/" not in record
    assert approvals.parsed(record, "spec")["by"] == "owner"
