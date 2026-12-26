"""approvals.py: a head no verifier pass covers keeps the risk the passes on earlier heads give, so a commit landing
after a `Risk: high` verdict neither takes the gate's `risk:high` off nor lowers the rating (#2977)."""

from __future__ import annotations

from typing import Any

import pytest
from approvals_harness import (
    VERIFIED,
    approvals,
    gating,  # noqa: F401  (a fixture this module's tests take by name)
    judged_pr,
    judging,
    note,
)

OLD_HEAD = "c" * 40
HIGH = judging("high — it changes landing policy", commit=OLD_HEAD)
REMOVED = (
    "PR #7: removed the `risk:high` the gate added, since the verifier now judges the risk low"
)


def second(risk: str, *extra: str) -> dict[str, Any]:
    """Pass 2, on the new head, with the given closing lines."""
    review = judging(risk, heading="Verifier (claude), pass 2")
    return {**review, "body": review["body"] + "".join(f"{line}\n" for line in extra)}


def flagged_pr(*reviews: dict[str, Any]) -> dict[str, Any]:
    """The PR with the `risk:high` the gate added for pass 1, and the comment that says so."""
    pr = judged_pr(*reviews, labels=("risk:high",))
    pr["comments"]["nodes"].append(
        note(f"{approvals.flagged_note(None)}, since …", createdAt="2026-10-01T11:00:01Z")
    )
    return pr


def issues(pr: dict[str, Any]) -> list[dict[str, Any]]:
    return pr["closingIssuesReferences"]["nodes"]


@pytest.mark.parametrize("make", [flagged_pr, judged_pr], ids=["labelled", "label-gone"])
def test_a_head_no_pass_covers_rates_high_on_an_earlier_heads_verdict(make: Any) -> None:
    pr = make(HIGH)
    why = approvals.judged(pr, VERIFIED)
    assert why == (
        f"the verifier's pass 1 on {OLD_HEAD[:7]} says `Risk: high — it changes landing policy`"
    )
    assert approvals.rating(pr, issues(pr), VERIFIED).level == "high"


def test_check_merge_on_an_uncovered_head_leaves_the_gates_risk_high_on(
    gating: tuple[dict[str, Any], list[tuple[int, str]]],
    capsys: pytest.CaptureFixture[str],
    added: list[tuple[int, str, bool]],
) -> None:
    state, comments = gating
    state["pull"] = flagged_pr(HIGH)
    assert approvals.main(["check", "merge", "7"]) != 0
    assert (added, comments) == ([], [])
    assert REMOVED not in capsys.readouterr().err


def test_a_low_verdict_on_an_earlier_head_does_not_raise_an_uncovered_one() -> None:
    pr = judged_pr(judging("low — a flag", commit=OLD_HEAD))
    assert approvals.judged(pr, VERIFIED) is None
    assert approvals.rating(pr, issues(pr), VERIFIED).level == "low"


def test_a_pr_with_no_pass_at_all_has_no_judgment() -> None:
    assert approvals.judged(judged_pr(), VERIFIED) is None


def test_a_low_delta_pass_on_the_new_head_leaves_the_label_on(
    added: list[tuple[int, str, bool]],
) -> None:
    pr = flagged_pr(HIGH, second("low — the delta"))
    assert approvals.unflag(pr, issues(pr), VERIFIED) == []
    assert added == []


@pytest.mark.parametrize(
    "reviews",
    [(HIGH, second("low — the whole diff", "Scope: full")), (judging("low — the whole diff"),)],
    ids=["full-pass", "first-pass"],
)
def test_a_low_pass_over_the_whole_change_on_the_head_takes_the_label_off(
    reviews: tuple[dict[str, Any], ...], added: list[tuple[int, str, bool]]
) -> None:
    pr = flagged_pr(*reviews)
    assert approvals.unflag(pr, issues(pr), VERIFIED) == [REMOVED]
    assert added == [(7, "risk:high", False)]


def test_reviews_past_the_page_the_gate_reads_hold_an_uncovered_head_high() -> None:
    pr = judged_pr(judging("low — a flag", commit=OLD_HEAD))
    pr["reviews"]["totalCount"] = 101
    assert approvals.judged(pr, VERIFIED) == (
        "the gate can't read the verifier's `Risk:` line: PR #7 has more than 1 reviews: the gate reads one page"
    )
