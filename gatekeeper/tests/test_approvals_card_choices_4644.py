"""approvals.py card_refusal (#4644): Omnigent's question read-back holds `status`, `action` and `choices`
(`{header: chosen label}`), no `answers`, so a go chosen on a real card is read from `choices`."""

from __future__ import annotations

from typing import Any

import pytest
from approvals_harness import HEAD, approvals

APPROVE = f"Approve & land PR #7 at {HEAD[:12]} (Recommended)"


def card(choices: Any, action: str | None = "accept", status: str = "answered") -> dict[str, Any]:
    found: dict[str, Any] = {"question_id": "question_1", "status": status, "choices": choices}
    if action is not None:
        found["action"] = action
    return found


def refusal(found: dict[str, Any]) -> str | None:
    return approvals.card_refusal(found, "question_1", 7, HEAD)


def test_real_omnigent_payload_passes() -> None:
    assert refusal(card({"#7 merge": APPROVE})) is None


def test_missing_action_still_passes() -> None:
    assert refusal(card({"#7 merge": APPROVE}, action=None)) is None


@pytest.mark.parametrize("action", ["decline", "cancel", "dismiss"])
def test_non_accept_action_refused(action: str) -> None:
    assert "not accepted" in (refusal(card({"#7 merge": APPROVE}, action=action)) or "")


def test_non_approving_choice_refused() -> None:
    assert refusal(card({"#7 merge": f"Hold #7 at {HEAD[:12]}"})) is not None


def test_other_pr_refused() -> None:
    assert refusal(card({"#8 merge": f"Approve & land PR #8 at {HEAD[:12]}"})) is not None


def test_other_head_refused() -> None:
    assert refusal(card({"#7 merge": "Approve & land PR #7 at ffffffffffff"})) is not None


def test_prompt_naming_pr_and_head_with_bare_choice() -> None:
    found = card({"Merge PR #7 at head " + HEAD[:12] + "?": "Approve"})
    assert refusal(found) is None


def test_choice_alone_does_not_name_the_pr_when_a_prompt_exists() -> None:
    found = card({"q": APPROVE})
    found["questions"] = [{"question": "Merge something else?"}]
    assert refusal(found) is not None


@pytest.mark.parametrize("key", ["answers", "answer"])
def test_existing_answers_still_pass(key: str) -> None:
    found = {
        "question_id": "question_1",
        "status": "answered",
        "questions": [{"question": f"Merge PR #7 at head {HEAD[:12]}?"}],
        key: {"Merge PR #7 at head " + HEAD[:12] + "?": "Approve"}
        if key == "answers"
        else "Approve",
    }
    assert refusal(found) is None


def test_multi_select_choice_list_passes() -> None:
    assert refusal(card({"#7 merge": [APPROVE]})) is None


def test_promptless_card_with_answers_and_choices_does_not_self_verify() -> None:
    found = card({"q": "Approve"})
    found["answers"] = {"q": f"Approve #7 {HEAD[:12]}"}
    assert refusal(found) is not None
