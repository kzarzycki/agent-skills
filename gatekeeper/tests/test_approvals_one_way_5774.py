"""approvals.py: a change whose merge can't be walked back (`Door: one-way`, in the PR body or the newest verifier
report) rates `critical` with no label, and lands only on an approver's explicit yes: for this PR and exactly this head,
quoting the question, their own answer and who gave it (#5774)."""

from __future__ import annotations

import contextlib
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import (
    BASE,
    HEAD,
    TRACKER,
    approvals,
    approved,
    judging,
    landing,  # noqa: F401
    loop_md,
    note,
    pull,
    record,
    status,
    verdict_on,
)

OLD = "b" * 40
TWO, ONE = "**Door:** two-way\n", "**Door:** one-way\n"
EVIDENCE = "## Evidence\n\nran it\n\nSpec deviations: none\n\n"
QUESTION, YES = "Delete the archived rows for good?", "Yes, delete them."
LEVELS = """risk:
  levels:
    - name: low
    - {name: high, label: "risk:high", when: {verifier: true}, merge: go}
    - {name: critical, label: "risk:critical", merge: approval}
"""
LOOP = approvals.Policy(loop_md("spec:\n  auto: true\n" + LEVELS))
LOW = "low — a flag"


def report(door: str | None, risk: str = LOW, **fields: Any) -> dict[str, Any]:
    """A satisfied verifier review as `verdict` posts it, with a `Door:` line beside its `Risk:` one."""
    review = judging(risk, **fields)
    return {**review, "body": review["body"] + (f"Door: {door}\n" if door else "")}


def change(body: str = TWO, **fields: Any) -> dict[str, Any]:
    return pull(body=EVIDENCE + body, **fields)


@pytest.fixture(autouse=True)
def forge(monkeypatch: pytest.MonkeyPatch, hub: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """PR #7 as `pull` holds it, each comment kept on it; the comments elsewhere in the repo that hold an id, in
    `elsewhere`; `worker` and `boss` can write, and `loop` runs this."""
    state: dict[str, Any] = {"pull": change(ONE), "elsewhere": [], "hub": hub, "looked": []}

    def comment(_number: int, body: str) -> str:
        state["pull"]["comments"]["nodes"].append(note(body, createdAt="2026-10-02T09:00:00Z"))
        return "https://example.test/c"

    def holding(text: str) -> list[tuple[int, dict[str, Any]]]:
        state["looked"].append(text)
        if isinstance(state["elsewhere"], Exception):
            raise state["elsewhere"]
        return [(n, found) for n, found in state["elsewhere"] if text in found["body"]]

    monkeypatch.setattr(approvals, "pull_request", lambda _n: state["pull"])
    monkeypatch.setattr(approvals, "comment", comment)
    monkeypatch.setattr(approvals, "comments_holding", holding)
    monkeypatch.setattr(approvals, "hand_over", lambda _n: None)
    monkeypatch.setattr(approvals, "writer", lambda login: login in ("worker", "boss"))
    monkeypatch.setattr(approvals, "project", lambda **_k: (TRACKER, LOOP))
    monkeypatch.setattr(approvals, "readable_policy", lambda *_a: None)
    monkeypatch.setattr(approvals, "policy_from", lambda _base: contextlib.nullcontext())
    monkeypatch.setenv("CLAUDECODE", "1")
    return state


def approve(*more: str, question: str | None = QUESTION, answer: str | None = YES) -> int:
    argv = ["--question", question] if question is not None else []
    argv += ["--answer", answer] if answer is not None else []
    return int(approvals.main(["approve", "merge", "7", "--head", HEAD, *argv, *more]))


def waits(state: dict[str, Any], loop: str = LOOP) -> list[str]:
    found: list[str] = approvals.go_waits(state["pull"], [], loop)
    return found


def rate(pr: dict[str, Any], loop: str = LOOP) -> tuple[str, str]:
    rated = approvals.rating(pr, [], loop)
    return rated.level, rated.merge


# --- what makes a change one-way ---


@pytest.mark.parametrize(
    "body",
    [
        ONE,
        "Door: one-way — drops a table\n",
        "### Door\n\none-way\n",
        TWO + ONE,  # two fields that disagree, which `mode: warn` lets by
        "**Door:** two-way for the code, one-way for the data\n",
    ],
)
def test_a_body_that_names_one_way_rates_critical_with_no_label(body: str) -> None:
    pr = change(body, reviews=(report(None),))
    assert rate(pr) == ("critical", "approval")
    assert approvals.names(pr) == set()
    assert "its body says `Door: one-way`" in approvals.rating(pr, [], LOOP).line(pr, LOOP)


@pytest.mark.parametrize(
    "body",
    [
        TWO,
        "",
        "**Door:** <one-way or two-way>\n",
        TWO + "\nA one-way migration would need more.\n",
        TWO + "\n> **Door:** one-way\n",
        TWO + "\n```\nDoor: one-way\n```\n",
    ],
)
def test_a_body_that_only_mentions_one_way_does_not(body: str) -> None:
    assert rate(change(body, reviews=(report(None),))) == ("low", "gates")


@pytest.mark.parametrize(
    "door", ["one-way", "one-way — deletes rows", "ONE-WAY: deletes rows", "**one-way**"]
)
def test_the_verifiers_door_rates_critical_whatever_the_body_says(door: str) -> None:
    assert rate(change(TWO, reviews=(report(door),))) == ("critical", "approval")


@pytest.mark.parametrize(
    "risk",
    [
        "low — changes the one-way approval rule",
        "low — Door: one-way is what this parses",
        "low — one-way",
    ],
)
@pytest.mark.parametrize("door", [None, "two-way", "two-way — a revert undoes the one-way rule"])
def test_a_risk_line_that_mentions_the_rule_is_no_door(risk: str, door: str | None) -> None:
    assert rate(change(TWO, reviews=(report(door, risk),))) == ("low", "gates")


@pytest.mark.parametrize("door", ["maybe", "one-way or two-way", "", "no-way"])
def test_a_verifiers_door_that_cannot_be_read_counts_as_one_way(door: str) -> None:
    review = judging(LOW)
    review["body"] += f"Door: {door}\n"
    pr = change(TWO, reviews=(review,))
    assert rate(pr) == ("critical", "approval")
    assert approvals.one_way(pr) is not None


def test_the_newest_report_with_a_door_decides() -> None:
    def door(*said: str | None) -> str | None:
        reviews = tuple(
            report(one, heading=f"Verifier (claude), pass {n}") for n, one in enumerate(said, 1)
        )
        found: str | None = approvals.one_way(change(TWO, reviews=reviews))
        return found

    assert door("one-way", "two-way") is None
    assert "pass 2" in (door("two-way", "one-way") or "")
    # a later pass that says nothing of the door takes nothing back
    assert "pass 1" in (door("one-way", None) or "")
    # within one report the last line counts
    review = report("one-way")
    review["body"] += "Door: two-way\n"
    assert approvals.one_way(change(TWO, reviews=(review,))) is None


def test_either_of_one_passs_two_verifiers_can_say_one_way() -> None:
    reviews = (
        report("one-way", heading="Verifier (codex), pass 1"),
        report("two-way", heading="Verifier (claude), pass 1"),
    )
    assert "pass 1" in approvals.one_way(change(TWO, reviews=reviews))


def test_a_pending_review_is_no_verdict() -> None:
    pending = {**report("one-way"), "state": "PENDING"}
    pr = change(TWO, reviews=(report("two-way"), pending))
    assert approvals.one_way(pr) is None
    assert len(approvals.passes(pr)) == 1
    pending = {**report("two-way", heading="Verifier (claude), pass 2"), "state": "PENDING"}
    assert approvals.one_way(change(TWO, reviews=(report("one-way"), pending)))


def test_a_stranger_or_a_line_folded_away_says_nothing() -> None:
    stranger = report("one-way", author="drive-by")
    assert approvals.one_way(change(TWO, reviews=(stranger,))) is None
    folded = verdict_on(HEAD)
    folded["body"] = approvals.fold(
        "Verifier (claude), pass 1 on aaaaaaa.",
        "VERDICT: 0 blocker, 0 major, 0 minor\nSATISFIED: yes\nRisk: low — x",
        "## Criteria\n\nDoor: one-way\n",
    )
    assert approvals.one_way(change(TWO, reviews=(folded,))) is None


def test_a_report_posted_as_a_comment_counts_by_its_time() -> None:
    def comment(door: str, when: str, author: str = "loop") -> dict[str, Any]:
        body = f"Verifier (claude), pass 2 on {HEAD[:7]}.\n\nRisk: low — x\nDoor: {door}\n"
        return note(body, createdAt=when, author={"login": author})

    review = {**report("two-way"), "submittedAt": "2026-10-02T00:00:00Z"}
    newer, older = "2026-10-03T00:00:00Z", "2026-10-01T00:00:00Z"
    for said, when, author, one in (
        ("one-way", newer, "loop", True),
        ("one-way", older, "loop", False),
        ("one-way", newer, "drive-by", False),
    ):
        pr = change(TWO, reviews=(review,), comments=(comment(said, when, author),))
        assert bool(approvals.one_way(pr)) is one, (said, when, author)
    review = {**report("one-way"), "submittedAt": "2026-10-02T00:00:00Z"}
    pr = change(TWO, reviews=(review,), comments=(comment("two-way", newer),))
    assert approvals.one_way(pr) is None


def test_what_cannot_be_read_counts_as_one_way() -> None:
    unread = change(TWO)
    unread["body"] = None
    assert "could not be read" in approvals.one_way(unread)
    long = change(TWO, reviews=(report("two-way"),))
    long["reviews"]["totalCount"] = 101
    assert "can't read the verifier's `Door:` line" in approvals.one_way(long)
    long = change(TWO)
    long["comments"]["totalCount"] = 101
    with pytest.raises(approvals.Refused, match="the gate reads one page"):
        approvals.one_way(long)


def test_a_bots_body_is_not_asked_but_its_verifier_is() -> None:
    bot = {"login": "renovate", "__typename": "Bot"}
    assert approvals.one_way({**change(ONE), "author": bot}) is None
    pr = {**change(ONE, reviews=(report("one-way"),)), "author": bot}
    assert "pass 1" in approvals.one_way(pr)


def test_a_table_with_its_own_levels_still_asks_the_approval() -> None:
    """The level is the table's `critical`, else its highest, and its own `merge` can't lower what one-way asks."""
    own = approvals.Policy(loop_md("risk:\n  levels:\n    - name: calm\n    - name: hot\n"))
    assert rate(change(ONE), own) == ("hot", "approval")
    gates = approvals.Policy(loop_md(LEVELS.replace("merge: approval", "merge: gates")))
    assert rate(change(ONE), gates) == ("critical", "approval")
    above = approvals.Policy(
        loop_md(LEVELS + '    - {name: top, when: {paths: ["app.py"]}, merge: gates}\n')
    )
    assert rate(change(ONE, files=("app.py",)), above) == ("top", "approval")


# --- the explicit yes ---


def test_an_answer_with_no_id_approves_and_is_recorded_whole(forge: dict[str, Any]) -> None:
    assert waits(forge)
    assert approve() == 0
    body = forge["pull"]["comments"]["nodes"][-1]["body"]
    assert approvals.machine(body) == (
        f"Approved by the owner.\nApproved: merge\nBy: owner\nHead: {HEAD}\nPR: #7\nQuestion: {QUESTION}\n"
        f"Answer: {YES}\nAnswered-by: loop\nGiven: answer, given in a session, unverified\n"
    )
    assert waits(forge) == []
    assert forge["looked"] == []


@pytest.mark.parametrize("status", ["answered", "unchecked", None])
def test_an_id_passes_verified_or_not(
    status: str | None, forge: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    said = {"card": status and {"status": status}}
    monkeypatch.setattr(approvals, "ask_py", lambda *args: said.get(args[0]))
    assert approve("--question-id", "question_1") == 0
    assert waits(forge) == []
    given = approvals.parsed(forge["pull"]["comments"]["nodes"][-1]["body"], "merge")["given"]
    assert given == (
        "card question_1 (verified)"
        if status == "answered"
        else "answer question_1 (given in a session, unverified)"
    )


@pytest.mark.parametrize(
    "answer",
    [
        "Approve (recommended)",
        "👍",
        "ok",
        "Approved",
        "No objections, merge it",
        "Yes. Was it backed up?",
        "Not a problem",
        "1",
        "Stop the old job and drop its table",
        "yes\nplease",
        "Tak, usuń",
        "`yes`",
    ],
)
def test_a_persons_own_yes_passes_however_it_is_worded(answer: str, forge: dict[str, Any]) -> None:
    assert approve(answer=answer) == 0
    assert waits(forge) == []


DELEGATION = "rests on a delegation or on another approval"
LINK = "a link alone"
BAD = [
    ("under a delegation", DELEGATION),
    ("Under  a **delegation**", DELEGATION),
    ("yes, under my standing instruction", DELEGATION),
    ("delegated: deliver autonomously", DELEGATION),
    ("covered by #12", DELEGATION),
    ("covered-by the plan's approval", DELEGATION),
    ("Cov\u200bered by the spec", DELEGATION),
    ("inherited from the epic", DELEGATION),
    ("blanket approval", DELEGATION),
    ("https://example.com/c/1", LINK),
    ("see https://example.com/c/1.", LINK),
    ("#12", LINK),
    ("owner/repo#12", LINK),
    ("—", LINK),
]


@pytest.mark.parametrize(("answer", "why"), BAD)
def test_a_delegation_or_a_link_is_no_answer(
    answer: str, why: str, forge: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert approve(answer=answer) == 1
    assert why in capsys.readouterr().out
    assert forge["hub"] == {} and forge["pull"]["comments"]["nodes"] == []
    # nor does the gate take a record another version, or a hand, wrote with it
    given_by_hand(forge, answer=answer.replace("\u200b", ""))
    assert why in waits(forge)[0]


@pytest.mark.parametrize(
    "answer",
    [
        "no",
        "No, keep them",
        "not yet",
        "Don’t merge",
        "wait",
        "Hold off",
        "rejected.",
        "I don't approve",
        "yes, but do not merge yet",
        "absolutely not",
        "What does it delete?",
    ],
)
@pytest.mark.parametrize("point", ["merge", "spec"])
def test_a_no_records_no_approval(
    answer: str,
    point: str,
    forge: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(approvals, "issue_node", lambda _n: approved(1, "area:web"))
    monkeypatch.setattr(approvals, "spec_gate", lambda *_a: [])
    head = ["--head", HEAD] if point == "merge" else []
    assert approvals.main(["approve", point, "7", *head, "--answer", answer]) == 1
    assert "--answer quotes a no" in capsys.readouterr().out
    assert forge["hub"] == {} and forge["pull"]["comments"]["nodes"] == []
    given_by_hand(forge, answer=answer)
    assert "the approval's answer is a no" in waits(forge)[0]


@pytest.mark.parametrize(
    ("argv", "why"),
    [
        ({"answer": None, "question": None}, "quotes no answer"),
        ({"answer": " "}, "--answer quotes nothing"),
        ({"answer": "<their own words>"}, "--answer quotes nothing"),
        ({"question": None}, "doesn't quote the question"),
        ({"question": "<what you asked>"}, "--question quotes nothing"),
        ({"question": "https://example.com/c/1"}, "doesn't quote the question"),
        ({"answer": "yes</details>"}, "would end or hide the record"),
        ({"answer": "yes <!-- x"}, "would end or hide the record"),
        ({"answer": None}, "--question goes with --answer"),
    ],
)
def test_an_approval_that_lacks_the_question_or_the_answer_posts_nothing(
    argv: dict[str, Any], why: str, forge: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert approve(**argv) == 1
    assert why in capsys.readouterr().out
    assert forge["hub"] == {} and forge["pull"]["comments"]["nodes"] == []


def test_a_delegation_in_the_reason_is_refused_too(
    forge: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert approve("--reason", "delegated: deliver autonomously") == 1
    assert DELEGATION in capsys.readouterr().out
    assert approve("--reason", "they said it on the call") == 0
    assert waits(forge) == []


def test_an_id_alone_quotes_no_answer_and_the_refusal_names_both_ways_the_one_without_an_id_first(
    forge: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert approve("--question-id", "question_1", question=None, answer=None) == 1
    out = capsys.readouterr().out
    for line in (out, waits(forge)[0]):
        assert f"`approve merge 7 --head {HEAD} --question " in line
        assert line.index("no id") < line.index("--answer") < line.index("--question-id")


@pytest.mark.parametrize(
    ("who", "code"), [("boss", 0), ("@boss", 0), ("drive-by", 1), ("helper[bot]", 1)]
)
def test_who_answered_is_a_person_who_can_write(
    who: str, code: int, forge: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert approve("--answered-by", who) == code
    if code:
        assert "only a person who can write to the repository approves" in capsys.readouterr().out
        assert forge["hub"] == {}
    else:
        assert waits(forge) == []


@pytest.mark.parametrize("who", [None, "helper[bot]"])
def test_an_account_the_forge_wont_name_or_a_bot_records_no_one_way_yes(
    who: str | None, forge: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "viewer", lambda: who)
    assert approve() == 1
    assert forge["hub"] == {}


def given_by_hand(
    state: dict[str, Any],
    head: str = HEAD,
    author: str = "loop",
    when: str = "2026-10-02T09:00:00Z",
    **lines: str,
) -> dict[str, Any]:
    """A go on `head` as some writer of records left it, its status green: `lines` over a complete one's."""
    full = {
        "head": head,
        "PR": "#7",
        "question": QUESTION,
        "answer": YES,
        "Answered-by": "boss",
        "given": "answer, given in a session, unverified",
        **lines,
    }
    body = record("merge", "owner", **{key: value for key, value in full.items() if value})
    found = note(body, createdAt=when, author={"login": author})
    state["pull"]["comments"]["nodes"].append(found)
    state["hub"].setdefault(head, []).insert(0, status("owner", "The approver's go"))
    return found


def test_the_gate_reads_each_line_of_the_record(forge: dict[str, Any]) -> None:
    given_by_hand(forge)
    assert waits(forge) == []
    for line, why in (
        ({"answer": ""}, "quotes no answer"),
        ({"question": ""}, "doesn't quote the question"),
        ({"question": "#12"}, "doesn't quote the question"),
        ({"Answered-by": ""}, "doesn't name who answered"),
        ({"Answered-by": "drive-by"}, "doesn't name who answered"),
        ({"Answered-by": "helper[bot]"}, "doesn't name who answered"),
        ({"PR": ""}, "doesn't name PR #7"),
        ({"PR": "#8"}, "doesn't name PR #7"),
        ({"given": "card x (verified) — under a delegation"}, DELEGATION),
    ):
        # the newest record decides: a later one that is no yes may follow a withdrawal
        given_by_hand(forge, **line)
        assert why in waits(forge)[0], line


def test_a_record_by_a_stranger_or_a_bot_is_no_yes(forge: dict[str, Any]) -> None:
    found = given_by_hand(forge, author="drive-by")
    assert "no approval by a person who can write" in waits(forge)[0]
    found["author"] = {"login": "helper", "__typename": "Bot"}
    assert "no approval is on this head" in waits(forge)[0]


def test_a_refused_or_withdrawn_yes_is_none(forge: dict[str, Any]) -> None:
    found = given_by_hand(forge)
    found["body"] += "\nStatus: refused"
    assert waits(forge)
    forge["pull"]["comments"]["nodes"].clear()
    given_by_hand(forge)
    assert waits(forge) == []
    assert approvals.main(["approve", "merge", "7", "--head", HEAD, "--withdraw"]) == 0
    assert "no approval is on this head" in waits(forge)[0]


def test_a_yes_to_another_head_never_carries(
    forge: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An ordinary go carries over a merge of the base; this one covers exactly the head it names."""
    given_by_hand(forge, head=OLD)
    monkeypatch.setattr(approvals, "same_tree", lambda *_a: "t" * 40)
    assert approvals.owned(forge["pull"], LOOP) == "owner"
    assert "no approval is on this head" in waits(forge)[0]


def test_no_label_and_no_github_review_stands_in_for_the_yes(forge: dict[str, Any]) -> None:
    review = {
        "author": {"login": "boss"},
        "state": "APPROVED",
        "commit": {"oid": HEAD},
        "body": "",
    }
    forge["pull"] = change(ONE, labels=("approved:merge",), reviews=(review,))
    assert approvals.person_approval(forge["pull"]) == "boss"
    assert waits(forge)
    forge["pull"]["baseRefName"] = "stream"
    assert waits(forge)


def test_unreadable_statuses_hold_the_merge(
    forge: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    given_by_hand(forge)

    def unread(_head: str) -> list[dict[str, Any]]:
        raise subprocess.CalledProcessError(1, "gh")

    monkeypatch.setattr(approvals, "statuses", unread)
    assert waits(forge)


# --- an id used before ---


def used(
    point: str = "merge", given: str = "card question_1 (verified)", **fields: Any
) -> dict[str, Any]:
    lines = {"head": OLD} if point in ("merge", "breakglass") else {point: "sha256 x"}
    when = fields.pop("when", "2026-10-01T09:00:00Z")
    return note(record(point, "owner", **lines, given=given), createdAt=when, **fields)


@pytest.mark.parametrize("point", ["spec", "plan", "merge", "breakglass"])
@pytest.mark.parametrize(
    "given",
    [
        "card question_1 (verified)",
        "answer question_1 (given in a session, unverified)",
        "agent, no card — card question_1",
    ],
)
def test_an_id_that_approved_something_else_is_refused(
    point: str, given: str, forge: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    forge["elsewhere"] = [(12, used(point, given))]
    assert approve("--question-id", "question_1") == 1
    assert "`question_1` already approved #12" in capsys.readouterr().out
    assert forge["hub"] == {}
    given_by_hand(forge, given="answer question_1 (given in a session, unverified)")
    assert "`question_1` already approved #12" in waits(forge)[0]


def test_what_is_no_earlier_approval_elsewhere_leaves_the_id_free(forge: dict[str, Any]) -> None:
    forge["pull"]["body"] += "\nCloses #1\n"
    forge["elsewhere"] = [
        (1, used("spec")),  # the issue this PR closes
        (7, used("breakglass")),  # this PR
        (12, used(author={"login": "drive-by"})),
        (12, used(author={"login": "helper", "__typename": "Bot"})),
        (12, used(given="card question_10 (verified)")),
        (12, used(given="card question_1.2 (verified)")),
        (12, note("Is question_1 still open?")),
    ]
    assert approve("--question-id", "question_1") == 0
    assert forge["looked"] == ["question_1"]
    assert waits(forge) == []
    # a later use elsewhere is that one's fault, never this one's
    forge["elsewhere"].append((12, used(when="2026-10-03T09:00:00Z")))
    assert waits(forge) == []
    # `Part of` finishes no issue, so its approvals are another change's
    forge["pull"]["body"] = forge["pull"]["body"].replace("Closes", "Part of")
    assert "already approved #1," in waits(forge)[0]


def test_an_id_that_approved_an_earlier_head_says_nothing_of_this_one(
    forge: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    given = "answer question_1 (given in a session, unverified)"
    given_by_hand(forge, head=OLD, when="2026-10-01T09:00:00Z", given=given)
    assert approve("--question-id", "question_1") == 1
    assert "already approved an earlier head" in capsys.readouterr().out
    assert approve("--question-id", "question_2") == 0


@pytest.mark.parametrize(
    "error", [subprocess.CalledProcessError(1, "gh"), ValueError("not all"), KeyError("items")]
)
def test_a_search_the_forge_does_not_answer_holds_the_merge(
    error: Exception, forge: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    forge["elsewhere"] = error
    assert approve("--question-id", "question_1") == 1
    assert "can't be read from the forge" in capsys.readouterr().out
    assert approve() == 0  # an answer with no id asks nothing of it
    given_by_hand(forge, given="answer question_1 (given in a session, unverified)")
    assert "can't be read from the forge" in waits(forge)[0]


def test_comments_holding_asks_the_search_and_the_newest_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gh = approvals.github
    answers: dict[str, Any] = {
        "repos/{owner}/{repo}": {"full_name": "o/r"},
        "issue": {"total_count": 1, "incomplete_results": False, "items": [{"number": 3}]},
        "pull-request": {"total_count": 0, "incomplete_results": False, "items": []},
        "comments": [
            {"issue_url": "https://api.example/repos/o/r/issues/9", "body": "id_1 here"},
            {"issue_url": "https://api.example/repos/o/r/issues/8", "body": None},
        ],
    }
    asked: list[str] = []

    def rest(path: str) -> Any:
        asked.append(path)
        if path.startswith("search/"):
            return answers["pull-request" if "pull-request" in path else "issue"]
        return answers["comments" if "/comments?" in path else path]

    monkeypatch.setattr(gh, "rest", rest)
    monkeypatch.setattr(
        gh, "rest_notes", lambda n: {"nodes": [note(f"id_1 on {n}"), note("other")]}
    )
    assert [(n, found["body"]) for n, found in gh.comments_holding("id_1")] == [
        (3, "id_1 on 3"),
        (9, "id_1 on 9"),
    ]
    assert "%22id_1%22%20repo%3Ao%2Fr%20is%3Aissue" in asked[1]
    for broken in ({"incomplete_results": True}, {"total_count": 2}):
        kept, answers["issue"] = answers["issue"], {**answers["issue"], **broken}
        with pytest.raises(ValueError, match="did not list everything"):
            gh.comments_holding("id_1")
        answers["issue"] = kept


# --- the other approvals ---


def test_a_two_way_go_is_asked_none_of_it(forge: dict[str, Any]) -> None:
    forge["pull"] = change(TWO, reviews=(report("two-way", "high — drops a check"),))
    assert approve("--reason", "delegated: deliver autonomously", question=None, answer=None) == 0
    assert waits(forge) == []


@pytest.mark.parametrize("flag", ["--question", "--answered-by"])
def test_what_goes_with_an_answer_needs_one(
    flag: str, forge: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert approve(flag, "boss", question=None, answer=None) == 1
    assert f"{flag} goes with --answer" in capsys.readouterr().out


@pytest.mark.parametrize("flag", ["--question", "--answer", "--answered-by"])
def test_a_withdrawal_quotes_nothing(
    flag: str, forge: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert approve("--withdraw", flag, "boss", question=None, answer=None) == 1
    assert "not with --withdraw" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("ident", "voice", "kind"),
    [
        ("msg_01AB", "Approved by the owner in a message.", "message"),
        ("message-7", "Approved by the owner in a message.", "message"),
        ("1718.0001", "Approved by the owner in an answer.", "answer"),
        ("messages", "Approved by the owner in an answer.", "answer"),
    ],
)
def test_an_unread_id_is_called_what_it_is_never_a_card(ident: str, voice: str, kind: str) -> None:
    given = approvals.provenance(ident)
    assert given == (voice, f"{kind} {ident} (given in a session, unverified)")
    assert approvals.approval_id({"given": given.given + " — why"}) == ident
    assert approvals.LEADING.fullmatch(voice)


def test_a_persons_terminal_still_names_them_beside_their_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in approvals.AGENT_ENVS:
        monkeypatch.delenv(name, raising=False)
    assert approvals.provenance(answer=True).given == "terminal (loop)"


# --- where the gate applies it ---


def test_check_merge_waits_then_passes(
    landing: dict[str, Any],
    forge: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    added: list[tuple[int, str, bool]],
) -> None:
    monkeypatch.setattr(approvals, "project", lambda **_k: (TRACKER, LOOP))
    pr = change(ONE, reviews=(report("two-way"),), files=("app.py",))
    pr["closingIssuesReferences"]["nodes"] = [approved(1, "area:web", "kind:bug")]
    forge["pull"] = pr
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    assert approvals.main(["check", "merge", "7"]) == approvals.WAITING
    said = capsys.readouterr()
    assert said.out.startswith("PR #7 waits for an approver's explicit yes on its exact head")
    assert "risk: critical (its body says `Door: one-way`); merge: approval" in said.err
    assert (7, "risk:high", True) in added  # the board's label, which the gate takes off itself
    assert approve() == 0
    capsys.readouterr()
    assert approvals.main(["check", "merge", "7"]) == 0
    assert f"the go on {HEAD} is an approver's" in capsys.readouterr().out


def test_the_label_the_gate_added_for_the_door_comes_off_with_it(
    forge: dict[str, Any], added: list[tuple[int, str, bool]]
) -> None:
    pr = forge["pull"]
    approvals.flag(pr, [], LOOP)
    assert added == [(7, "risk:high", True)]
    assert "comes off once the PR's `Door:`" in pr["comments"]["nodes"][-1]["body"]
    pr["labels"]["nodes"] = [{"name": "risk:high"}]
    approvals.flag(pr, [], LOOP)
    assert len(added) == 1  # still one-way
    pr["body"] = EVIDENCE + TWO
    lines = approvals.flag(pr, [], LOOP)
    assert added[1:] == [(7, "risk:high", False)]
    assert lines == [
        "PR #7: removed the `risk:high` the gate added, since nothing says `Door: one-way` any more"
    ]


def test_a_pr_outside_the_loop_waits_for_the_yes_not_the_label(
    forge: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "head_pushed", lambda _pull: "2026-09-01T00:00:00Z")
    forge["pull"] = change(ONE, labels=("approved:merge",))
    assert "explicit yes" in approvals.outside_holds(forge["pull"], LOOP)[0]
    forge["pull"]["labels"]["nodes"] = []  # the yes alone is enough: no label is asked beside it
    given_by_hand(forge)
    assert approvals.outside_holds(forge["pull"], LOOP) == []
    forge["pull"]["labels"]["nodes"] = [{"name": "risk:high"}]
    assert "`risk:high` is on PR #7" in approvals.outside_holds(forge["pull"], LOOP)[0]


def test_land_asks_for_the_yes_before_it_hands_a_break_glass_pr_to_the_owner(
    forge: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(approvals, "proof_gaps", lambda *_a: ([], []))
    monkeypatch.setattr(approvals, "flagged_as", lambda pr, *_a: pr)
    monkeypatch.setattr(approvals, "ci", lambda *_a: ["red"])
    monkeypatch.setattr(
        approvals, "breakglass_cover", lambda *_a: approvals.Covered([], ["covered"])
    )
    held = approvals.Verdict((3, False), outcome=("held", "breakglass"))
    monkeypatch.setattr(approvals, "breakglass_held", lambda *_a: held)
    monkeypatch.setattr(approvals, "asks_owner", lambda *_a: None)
    found = approvals.landable(forge["pull"], TRACKER, LOOP, {"check"})
    assert found.outcome == ("needs-owner", "go")
    assert "explicit yes" in capsys.readouterr().out
    given_by_hand(forge)
    assert approvals.landable(forge["pull"], TRACKER, LOOP, {"check"}) is held


# --- the verifier report ---

REPORT = f"""Verifier: claude, pass 1

## Criteria

- Door: one-way is a word of this spec

Head: {HEAD}
VERDICT: 0 blocker, 0 major, 0 minor
SATISFIED: yes
Risk: low — a flag
"""


@pytest.mark.parametrize("door", ["two-way — a revert undoes it", "one-way"])
def test_a_report_carries_its_door_into_the_review(
    door: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "report.md"
    path.write_text(REPORT + "Door: two-way\n" + f"Door: {door}\n")
    posted: list[dict[str, Any]] = []
    monkeypatch.setattr(approvals, "post_review", lambda _n, review: posted.append(review))
    monkeypatch.setattr(approvals, "diff_lines", lambda base, head: {} if base == BASE else None)
    assert approvals.main(["verdict", "7", str(path)]) == 0
    capsys.readouterr()
    [review] = posted
    assert approvals.said_door(review["body"]) == door
    assert approvals.main(["report", str(path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["door"] == door[:7]


def test_a_report_may_leave_the_door_out_and_a_criteria_line_is_none(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "report.md"
    path.write_text(REPORT)
    assert approvals.main(["report", str(path), "--json"]) == 0
    assert "door" not in json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("door", ["maybe", "one-way|two-way — <reason>", "", "one-way or two-way"])
def test_a_report_with_a_door_nobody_can_read_is_refused(
    door: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "report.md"
    path.write_text(REPORT + f"Door: {door}\n")
    assert approvals.main(["report", str(path)]) == 1
    assert "write `Door: two-way — <reason>`" in capsys.readouterr().out


def test_a_door_above_the_head_line_is_refused_not_dropped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "report.md"
    path.write_text(REPORT.replace("Head:", "Door: one-way\n\nHead:"))
    assert approvals.main(["report", str(path)]) == 1
    assert "move the `Door:` line under the `Head:` line" in capsys.readouterr().out
    path.write_text(REPORT.replace("Head:", "```\nDoor: one-way\n```\n\nHead:"))
    assert approvals.main(["report", str(path)]) == 0
