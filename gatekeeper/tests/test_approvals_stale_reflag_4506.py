"""approvals.py: a stale gate run neither re-adds `risk:high` after a newer `Scope: full`, `Risk: low` pass, nor locks
the label it re-added for the owner (#4506)."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest
from approvals_harness import (
    HEAD,
    VERIFIED,
    approvals,
    gating,  # noqa: F401  (a fixture this module's tests take by name)
    judged_pr,
    judging,
    note,
)

HIGH = "high — it changes landing policy"
WHY = f"it matches a risk rule (verifier): the verifier's pass 1 on {HEAD[:7]} says `Risk: {HIGH}`"


def full_low(number: int = 2) -> dict[str, Any]:
    """A later pass on the head that re-read the whole change and judged it low."""
    review = judging("low — the lead's reason holds", heading=f"Verifier (claude), pass {number}")
    return {**review, "body": review["body"] + "Scope: full\n"}


def flagged(at: str, author: str = "loop") -> dict[str, Any]:
    """The gate's FLAGGED comment for pass 1, dated `at`."""
    return note(
        f"{approvals.flagged_note(None)}, since {WHY}. A later pass that says `Scope: full` and `Risk: low` takes it off.\n",
        createdAt=at,
        author={"login": author},
    )


def labelled(at: str, actor: str = "loop") -> dict[str, Any]:
    return {
        "__typename": "LabeledEvent",
        "createdAt": at,
        "actor": {"__typename": "User", "login": actor},
        "label": {"name": "risk:high"},
    }


def raced(
    *reviews: dict[str, Any], events: list[dict[str, Any]], notes: list[dict[str, Any]]
) -> dict[str, Any]:
    pr = judged_pr(*reviews, labels=("risk:high",))
    pr["timelineItems"]["nodes"] = events
    pr["comments"]["nodes"] = notes
    return pr


# the incident's timeline: pass 1 flagged at 20:42:42, the full low pass at 22:17:20, a stale run's re-flag at 22:17:30
# whose label GitHub dated a second after its comment, and a second copy of the low pass at 22:17:41
INCIDENT_EVENTS = [labelled("2026-10-01T20:42:42Z"), labelled("2026-10-01T22:17:31Z")]
INCIDENT_NOTES = [flagged("2026-10-01T20:42:42Z"), flagged("2026-10-01T22:17:30Z")]


def stale_and_fresh(
    monkeypatch: pytest.MonkeyPatch, fresh: dict[str, Any] | Exception
) -> tuple[dict[str, Any], list[tuple[int, str]]]:
    """A first read from before the full low pass, with no label (unflag took it off), and the forge's newer read."""
    comments: list[tuple[int, str]] = []
    monkeypatch.setattr(approvals, "comment", lambda number, body: comments.append((number, body)))

    def pull_request(_n: int) -> dict[str, Any]:
        if isinstance(fresh, Exception):
            raise fresh
        return fresh

    monkeypatch.setattr(approvals, "pull_request", pull_request)
    return judged_pr(judging(HIGH)), comments


def test_a_stale_read_adds_no_risk_high_after_a_newer_full_low_pass(
    monkeypatch: pytest.MonkeyPatch, added: list[tuple[int, str, bool]]
) -> None:
    stale, comments = stale_and_fresh(monkeypatch, judged_pr(judging(HIGH), full_low()))
    lines = approvals.flag(stale, stale["closingIssuesReferences"]["nodes"], VERIFIED)
    assert (added, comments) == ([], [])
    assert lines == [
        "PR #7: added no `risk:high`, since a newer read finds the verifier judging the risk low"
    ]


def test_a_raise_another_run_already_made_posts_no_second_flagged_comment(
    monkeypatch: pytest.MonkeyPatch, added: list[tuple[int, str, bool]]
) -> None:
    again = raced(
        judging(HIGH),
        events=[labelled("2026-10-01T20:42:42Z")],
        notes=[flagged("2026-10-01T20:42:42Z")],
    )
    stale, comments = stale_and_fresh(monkeypatch, again)
    assert approvals.flag(stale, stale["closingIssuesReferences"]["nodes"], VERIFIED) == []
    assert (added, comments) == ([], [])


def test_a_pass_already_flagged_is_not_flagged_again_once_someone_took_the_label_off(
    monkeypatch: pytest.MonkeyPatch, added: list[tuple[int, str, bool]]
) -> None:
    again = judged_pr(judging(HIGH))
    again["comments"]["nodes"] = [flagged("2026-10-01T20:42:42Z")]
    stale, comments = stale_and_fresh(monkeypatch, again)
    assert approvals.flag(stale, stale["closingIssuesReferences"]["nodes"], VERIFIED) == [
        "PR #7: added no `risk:high`, since the gate already flagged it for this pass and someone took it off"
    ]
    assert (added, comments) == ([], [])


def test_a_failed_second_read_still_raises_since_a_raise_only_holds_the_merge(
    monkeypatch: pytest.MonkeyPatch, added: list[tuple[int, str, bool]]
) -> None:
    stale, comments = stale_and_fresh(
        monkeypatch, subprocess.CalledProcessError(1, "gh", stderr="HTTP 502\n")
    )
    assert approvals.flag(stale, stale["closingIssuesReferences"]["nodes"], VERIFIED) == []
    assert added == [(7, "risk:high", True)]
    assert comments[0][1].startswith(f"{approvals.flagged_note(None)}, since {WHY}.")


def test_a_fresh_high_read_still_raises_once(
    monkeypatch: pytest.MonkeyPatch, added: list[tuple[int, str, bool]]
) -> None:
    stale, comments = stale_and_fresh(monkeypatch, judged_pr(judging(HIGH)))
    assert approvals.flag(stale, stale["closingIssuesReferences"]["nodes"], VERIFIED) == []
    assert added == [(7, "risk:high", True)]
    assert len(comments) == 1


@pytest.mark.parametrize(
    "lows",
    [(full_low(),), (full_low(), full_low()), (full_low(2), full_low(3))],
    ids=["one", "copy", "two"],
)
def test_a_stale_re_flag_after_a_full_low_pass_comes_off_and_is_no_owner_raise(
    lows: tuple[dict[str, Any], ...],
) -> None:
    pr = raced(judging(HIGH), *lows, events=list(INCIDENT_EVENTS), notes=list(INCIDENT_NOTES))
    assert approvals.unflaggable(pr, pr["closingIssuesReferences"]["nodes"], VERIFIED) is not None


def test_check_merge_takes_the_stale_re_flag_off(
    gating: tuple[dict[str, Any], list[tuple[int, str]]],
    capsys: pytest.CaptureFixture[str],
    added: list[tuple[int, str, bool]],
) -> None:
    state, _ = gating
    state["pull"] = raced(
        judging(HIGH),
        full_low(),
        full_low(),
        events=list(INCIDENT_EVENTS),
        notes=list(INCIDENT_NOTES),
    )
    assert approvals.main(["check", "merge", "7"]) == 0
    out, err = capsys.readouterr()
    assert out == "PR #7: every proof holds\n"
    assert (
        "PR #7: removed the `risk:high` the gate added, since the verifier now judges the risk low"
        in err
    )
    assert added == [(7, "risk:high", False)]


@pytest.mark.parametrize(
    ("events", "notes"),
    [
        # the owner raised it after the full low pass, well after the gate's last comment
        ([*INCIDENT_EVENTS, labelled("2026-10-01T22:40:00Z", "owner")], list(INCIDENT_NOTES)),
        # within seconds of the gate's comment, but by another account
        (
            [labelled("2026-10-01T20:42:42Z"), labelled("2026-10-01T22:17:31Z", "owner")],
            list(INCIDENT_NOTES),
        ),
        # a label with no gate comment at all
        ([labelled("2026-10-01T22:17:31Z", "owner")], []),
    ],
    ids=["after-the-low-pass", "another-account", "no-gate-comment"],
)
def test_an_owner_raise_stays_locked(
    events: list[dict[str, Any]], notes: list[dict[str, Any]]
) -> None:
    pr = raced(judging(HIGH), full_low(), events=events, notes=notes)
    assert approvals.unflaggable(pr, pr["closingIssuesReferences"]["nodes"], VERIFIED) is None
