"""#4531: a repo with no `verifier` section reads `verifier.same_family` as `when_unavailable`, so a same-family verdict
lands at high risk only when its `Harnesses:` record shows every other-family candidate unavailable."""

from __future__ import annotations

import pytest
from approvals_harness import lands, writers  # noqa: F401
from test_approvals_same_family import SAME, with_setting

CLAUDE_AUTHOR = "## Evidence\n\nlog line\n\nImpl: cc/sonnet-5.5/high · Session: https://x/c/1\n"


def test_default_lands_a_same_family_high_risk_verdict_when_every_other_family_candidate_was_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = (
        "codex/m-codex=unavailable (usage limit, resets 2026-12-01 06:00Z);"
        " agy/gemini-4-neon-high=unavailable (usage limit); claude/m-claude=selected"
    )
    assert with_setting("", SAME, "high — risk", monkeypatch, CLAUDE_AUTHOR, record) == []


def test_default_refuses_a_same_family_verdict_when_an_other_family_candidate_was_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = "codex/m-codex=available; agy/gemini-4-neon-high=unavailable (usage limit); claude/m-claude=selected"
    found = with_setting("", SAME, "high — risk", monkeypatch, CLAUDE_AUTHOR, record)
    assert len(found) == 1
    assert "when_unavailable" in found[0] and "codex" in found[0]
