"""approvals.py card_refusal (#4529): an owner's free-text reply that opens with an affirmative lead-in (`ok Approve &
land PR #7 ...`) is a go, while `Hold`, `Don't approve` and unclear replies stay refused."""

from __future__ import annotations

from typing import Any

import pytest
from approvals_harness import HEAD, approvals

ASKED = f"Merge PR #7 at head {HEAD[:12]}?"


def card(answer: Any) -> dict[str, Any]:
    return {
        "question_id": "question_1",
        "status": "answered",
        "questions": [{"question": ASKED}],
        "answers": {ASKED: answer},
    }


@pytest.mark.parametrize(
    "answer",
    [
        "ok Approve & land PR #7",
        "OK, approve and land",
        "Yes approve",
        "okay: Approved",
        "go ahead approve",
        "Please approve this",
        "Approve",
    ],
)
def test_an_affirmative_lead_in_before_approve_is_a_go(answer: str) -> None:
    assert approvals.card_refusal(card(answer), "question_1", 7, HEAD) is None


@pytest.mark.parametrize(
    "answer",
    [
        "Hold",
        "ok hold",
        "Don't approve",
        "do not approve",
        "ok",
        "not ok approve",
        "maybe approve",
        "no, approve later",
        "",
    ],
)
def test_a_negative_hold_or_unclear_reply_is_no_go(answer: str) -> None:
    assert approvals.card_refusal(card(answer), "question_1", 7, HEAD) is not None
