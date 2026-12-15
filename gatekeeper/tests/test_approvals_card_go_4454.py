"""approvals.py: a card-verified owner's go (#4454). `approve merge --question-id <id>` reads the Omnigent question card
and records the go only when the owner answered it, approving, about this PR's head; a `merge: approval` level (by
default a `risk.critical_paths` change) takes only such a go, while a go recorded without a card (a delegate's word,
or an unverified record) is refused fail-closed by `check merge` and `land`. A `merge: go` level still takes either."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import (
    GITHUB_RULE,
    HEAD,
    add,
    approvals,
    lands,  # noqa: F401
    note,
    put_policy,
    record,
    status,
)
from test_approvals import LOW, OWNER_RECORD, gate, landing  # noqa: F401

CRITICAL = add(GITHUB_RULE, "risk", "critical_paths:\n  - src/orders/**\n")
CARD = {
    "question_id": "question_1",
    "status": "answered",
    "questions": [
        {
            "question": f"Merge PR #7 at head {HEAD[:12]}?",
            "options": [{"label": "Approve"}, {"label": "Hold"}],
        }
    ],
    "answers": {f"Merge PR #7 at head {HEAD[:12]}?": "Approve"},
}
CARD_RECORD = OWNER_RECORD + "Question: question_1\nCard: answered\n"
DELEGATE_HELD = (
    f"PR #7 waits for the owner's card-verified go on its head (`approve merge 7 --head {HEAD} --question-id <id>`),"
    " since it touches `src/orders/place.py`, which `risk.critical_paths` names (`src/orders/**`), so only an"
    f" approver approves its merge: the go on {HEAD} names no answered question card, so it may be a delegate's"
)


@pytest.fixture
def critical(landing: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The landing checkout with `risk.critical_paths`, a PR touching a listed path whose verifier says low; each comment
    and label lands on the PR, as GitHub reads it back; `card` is what the card read returns."""
    put_policy(Path(), CRITICAL)
    landing["pull"]["files"]["nodes"] = [{"path": "src/orders/place.py"}]
    landing["pull"]["reviews"]["nodes"] = [LOW]
    landing["posted"] = []
    landing["card"] = dict(CARD)
    landing["asked"] = []

    def comment(number: int, body: str) -> None:
        landing["posted"].append((number, approvals.machine(body)))
        landing["pull"]["comments"]["nodes"].append(note(body))

    def label(number: int, name: str, add: bool) -> None:
        nodes = landing["pull"]["labels"]["nodes"]
        nodes[:] = [n for n in nodes if n["name"] != name] + [{"name": name}] * add

    def card(question: str) -> dict[str, Any] | str:
        landing["asked"].append(question)
        return landing["card"]

    monkeypatch.setattr(approvals, "comment", comment)
    monkeypatch.setattr(approvals, "label", label)
    monkeypatch.setattr(approvals, "question_card", card)
    return landing


# --- (a) a delegate's or an unverified go is refused for a critical path ---


def test_a_go_recorded_without_a_card_holds_a_critical_path_pr(
    critical: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert gate(capsys, "approve", "merge", "7", "--head", HEAD) == (
        0,
        [f"PR #7: the approver's go is on {HEAD}"],
    )
    assert critical["asked"] == []  # no card named, none read
    assert gate(capsys, "check", "merge", "7") == (approvals.WAITING, [DELEGATE_HELD])


@pytest.mark.parametrize(
    "body",
    [
        OWNER_RECORD + "Question: question_1\n",  # a card named, never read `answered`
        OWNER_RECORD + "Card: answered\n",  # `answered` with no card to check
        OWNER_RECORD + "Question: \nCard: answered\n",
        CARD_RECORD + "\n" + OWNER_RECORD,  # a later go without one decides
    ],
    ids=["question-only", "card-only", "empty-question", "later-plain-go"],
)
def test_an_unverified_card_record_is_no_card(
    critical: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    capsys: pytest.CaptureFixture[str],
    body: str,
) -> None:
    for part in body.split("\n\n"):
        critical["pull"]["comments"]["nodes"].append(note(part))
    hub[HEAD] = [status("owner", f"The approver's go on {HEAD[:12]}")]
    assert approvals.card_question(critical["pull"], HEAD) is None
    assert gate(capsys, "check", "merge", "7") == (approvals.WAITING, [DELEGATE_HELD])


def test_a_withdrawal_after_the_card_leaves_no_card(critical: dict[str, Any]) -> None:
    nodes = critical["pull"]["comments"]["nodes"]
    nodes.append(note(CARD_RECORD))
    assert approvals.card_question(critical["pull"], HEAD) == "question_1"
    assert approvals.card_question(critical["pull"], "c" * 40) is None  # it names one head only
    nodes.append(note(f"Withdrawn: merge\nBy: owner\nHead: {HEAD}\n"))
    assert approvals.card_question(critical["pull"], HEAD) is None


def test_a_card_record_a_bot_wrote_is_no_card(critical: dict[str, Any]) -> None:
    critical["pull"]["comments"]["nodes"].append(
        {**note(CARD_RECORD), "author": {"login": "ci[bot]", "__typename": "Bot"}}
    )
    assert approvals.card_question(critical["pull"], HEAD) is None


def test_land_refuses_a_critical_path_pr_with_a_delegates_go_and_lands_it_on_the_owners_card(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """(a) and (c) through `land`: the delegate's go merges nothing; the card-verified go on the head lands it."""
    monkeypatch.setattr(approvals, "label", lambda *args, **kwargs: None)
    (lands["work"] / ".gatekeeper.yml").write_text(CRITICAL)
    head = lands["open"](7, {"src/orders/place.py": "orders\n"})
    pr = lands["pulls"][7]
    pr["files"] = {"nodes": [{"path": "src/orders/place.py"}]}
    pr["reviews"]["nodes"] = [{**LOW, "commit": {"oid": head}}]
    pr["comments"]["nodes"].append(note(OWNER_RECORD.replace(HEAD, head)))
    hub[head] = [status("owner", f"The approver's go on {head[:12]}")]
    code, lines = lands["land"]("7")
    assert code == approvals.WAITING, lines
    assert DELEGATE_HELD.replace(HEAD, head) in lines
    assert lands["merged"]() == []
    pr["comments"]["nodes"].append(note(CARD_RECORD.replace(HEAD, head)))
    code, lines = lands["land"]("7")
    assert code == 0, lines
    assert f"PR #7: the go on {head} is an approver's" in lines
    assert lands["merged"]() == ["7"]


# --- (b) `approve merge --question-id` verifies the card, fail-closed ---


@pytest.mark.parametrize(
    ("card", "why"),
    [
        ({**CARD, "status": "waiting"}, "is `waiting`, not `answered`"),
        ({**CARD, "status": "resolved_by_session"}, "is `resolved_by_session`, not `answered`"),
        ({**CARD, "status": "dismissed"}, "is `dismissed`, not `answered`"),
        ({"question_id": "question_1", "status": "unknown"}, "is `unknown`, not `answered`"),
        ({k: v for k, v in CARD.items() if k != "status"}, "is `unknown`, not `answered`"),
        ({**CARD, "resolved_by": "a-session"}, "was resolved by a-session"),
        ({**CARD, "answers": {"Merge PR #7?": "Hold"}}, "answer 'Hold' is no go"),
        ({**CARD, "answers": ["Don't approve"]}, 'answer "Don\'t approve" is no go'),
        ({**CARD, "answers": []}, "records no answer"),
        (
            {**CARD, "questions": [{"question": f"Merge PR #8 at head {HEAD[:12]}?"}]},
            "does not name PR #7",
        ),
        (
            {**CARD, "questions": [{"question": "Merge PR #7 at head cccccccccccc?"}]},
            "does not name PR #7",
        ),
        (
            {**CARD, "questions": [{"question": f"Merge PR #70 at head {HEAD[:12]}?"}]},
            "does not name PR #7",
        ),
        ("Omnigent can't be read: HTTP 502", "can't be verified: Omnigent can't be read: HTTP 502"),
    ],
    ids=[
        "waiting",
        "resolved-by-session",
        "dismissed",
        "unknown",
        "no-status",
        "resolved-by",
        "hold",
        "dont-approve",
        "no-answer",
        "other-pr",
        "other-head",
        "pr-prefix",
        "unreadable",
    ],
)
def test_approve_merge_with_a_question_id_refuses_anything_but_the_owners_approving_answer(
    critical: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    capsys: pytest.CaptureFixture[str],
    card: dict[str, Any] | str,
    why: str,
) -> None:
    critical["card"] = card
    code, lines = gate(
        capsys, "approve", "merge", "7", "--head", HEAD, "--question-id", "question_1"
    )
    assert code == 1
    assert lines[0].startswith("PR #7: no go recorded: question question_1") and why in lines[0], (
        lines
    )
    assert (critical["posted"], hub) == ([], {})  # nothing written: no record, no status
    assert critical["asked"] == ["question_1"]


def test_approve_merge_reads_the_card_only_for_the_head_the_pr_has(
    critical: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, _ = gate(
        capsys, "approve", "merge", "7", "--head", "c" * 40, "--question-id", "question_1"
    )
    assert code == 1
    assert (critical["posted"], critical["asked"], hub) == ([], [], {})


@pytest.mark.parametrize(
    "argv",
    [
        ("approve", "spec", "7", "--question-id", "question_1"),
        ("approve", "merge", "7", "--head", HEAD, "--withdraw", "--question-id", "question_1"),
    ],
    ids=["spec", "withdraw"],
)
def test_a_question_id_belongs_to_a_merge_go_alone(
    critical: dict[str, Any], capsys: pytest.CaptureFixture[str], argv: tuple[str, ...]
) -> None:
    code, lines = gate(capsys, *argv)
    assert code == 1 and "--question-id belongs to `approve merge` without --withdraw" in lines[0]
    assert critical["asked"] == []


@pytest.mark.parametrize(
    "answers",
    [
        {f"Merge PR #7 at head {HEAD[:12]}?": "Approve"},
        ["Approved"],
        [{"label": "Approve merge"}],
        {f"Merge PR #7 at head {HEAD[:12]}?": ["approves"]},
    ],
    ids=["map", "list", "objects", "multi-select"],
)
def test_the_answer_shapes_a_card_may_hold_all_read_as_approving(answers: Any) -> None:
    assert approvals.card_refusal({**CARD, "answers": answers}, "question_1", 7, HEAD) is None


def test_options_offered_are_no_answer() -> None:
    """The card's `Approve` option is offered, not chosen: with no answer it approves nothing."""
    card = {k: v for k, v in CARD.items() if k != "answers"}
    assert (
        approvals.card_refusal(card, "question_1", 7, HEAD)
        == "question question_1 records no answer"
    )


# --- (c) the owner's card-verified go lands a critical path PR ---


def test_a_card_verified_go_clears_check_merge_on_its_head_until_a_push(
    critical: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert gate(capsys, "approve", "merge", "7", "--head", HEAD, "--question-id", "question_1") == (
        0,
        [f"PR #7: the approver's go is on {HEAD}, card-verified (question question_1)"],
    )
    assert critical["posted"][-1] == (7, CARD_RECORD)
    assert [(s["context"], s["state"]) for s in hub[HEAD]] == [("owner", "success")]
    assert gate(capsys, "check", "merge", "7") == (0, [f"PR #7: the go on {HEAD} is an approver's"])
    # a new push: the card was about the head the owner saw, not this one
    critical["pull"]["headRefOid"] = "c" * 40
    critical["pull"]["reviews"]["nodes"] = [{**LOW, "commit": {"oid": "c" * 40}}]
    code, lines = gate(capsys, "check", "merge", "7")
    assert code == approvals.WAITING and "card-verified go" in lines[0]


def test_a_card_verified_go_with_its_status_refused_still_carries_the_card(
    critical: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A cloud session's proxy refuses the `owner` status (#1816): the record alone carries the go, and its card."""

    def refused(*_args: Any, **_kwargs: Any) -> None:
        raise subprocess.CalledProcessError(1, "gh", stderr="gh: HTTP 403\n")

    monkeypatch.setattr(approvals, "post_status", refused)
    code, _ = gate(capsys, "approve", "merge", "7", "--head", HEAD, "--question-id", "question_1")
    assert code == 0
    assert critical["posted"][-1] == (7, CARD_RECORD + "Status: refused\n")
    assert gate(capsys, "check", "merge", "7") == (0, [f"PR #7: the go on {HEAD} is an approver's"])


# --- back compatibility: a `merge: go` level still takes a go without a card ---


def test_a_high_risk_change_still_takes_a_go_without_a_card(
    landing: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    put_policy(Path(), GITHUB_RULE)
    landing["pull"]["files"]["nodes"] = [{"path": ".github/ci.yml"}]
    landing["pull"]["labels"]["nodes"] = [{"name": "risk:high"}]
    landing["pull"]["comments"]["nodes"].append(note(record("merge", "owner", head=HEAD)))
    hub[HEAD] = [status("owner", f"The approver's go on {HEAD[:12]}")]
    assert gate(capsys, "check", "merge", "7") == (0, [f"PR #7: the go on {HEAD} is an approver's"])


# --- question_card: the read through omnigent_agent.py, fail-closed ---


def test_question_card_runs_the_omnigent_agents_question_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = tmp_path / "omnigent_agent.py"
    script.write_text("")
    monkeypatch.setattr(approvals, "agent_script", lambda: script)
    ran: list[list[str]] = []

    def run(argv: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        ran.append(argv)
        return subprocess.CompletedProcess(argv, 0, json.dumps(CARD), "")

    monkeypatch.setattr(approvals.subprocess, "run", run)
    assert approvals.question_card("question_1") == CARD
    assert ran[0][1:] == [str(script), "question", "question_1"]


@pytest.mark.parametrize(
    ("returncode", "stdout", "stderr", "why"),
    [
        (
            1,
            "",
            "question: question_1 can't be read: HTTP 404 Not Found\n",
            "Omnigent can't be read: question:",
        ),
        (0, "not json", "", "Omnigent answered no JSON"),
        (0, "[]", "", "Omnigent answered no card"),
    ],
    ids=["exit", "no-json", "no-object"],
)
def test_question_card_names_why_an_unreadable_card_is_none(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    returncode: int,
    stdout: str,
    stderr: str,
    why: str,
) -> None:
    script = tmp_path / "omnigent_agent.py"
    script.write_text("")
    monkeypatch.setattr(approvals, "agent_script", lambda: script)
    monkeypatch.setattr(
        approvals.subprocess,
        "run",
        lambda argv, **_kwargs: subprocess.CompletedProcess(argv, returncode, stdout, stderr),
    )
    found = approvals.question_card("question_1")
    assert isinstance(found, str) and found.startswith(why)
    assert approvals.card_refusal(found, "question_1", 7, HEAD) is not None


def test_question_card_without_the_omnigent_agents_skill_is_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "agent_script", lambda: tmp_path / "omnigent_agent.py")
    found = approvals.question_card("question_1")
    assert isinstance(found, str) and "is not installed here" in found


def test_question_card_that_times_out_is_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = tmp_path / "omnigent_agent.py"
    script.write_text("")
    monkeypatch.setattr(approvals, "agent_script", lambda: script)

    def hang(argv: list[str], **kwargs: Any) -> None:
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    monkeypatch.setattr(approvals.subprocess, "run", hang)
    found = approvals.question_card("question_1")
    assert isinstance(found, str) and found.startswith("reading it failed")
