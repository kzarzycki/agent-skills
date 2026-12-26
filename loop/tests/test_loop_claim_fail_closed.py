"""A loop claim fails closed (#4287): `claim()` records on an issue already assigned and fails closed on a refused
write, a loop config that opts into sessions (`.agents/loop.yml`'s `workflow.session_required: true`, the only opt-in;
`workflow.session_field_id` names the write target and requires nothing, #4755) refuses a claim with no session link, and `session_link()` never reads the
runner's primary session. The claim moved from the gatekeeper's `check build` to `loop.py claim --pr` with its records
unchanged (#4679); the gatekeeper's merge check no longer reads any of it (gatekeeper/tests/test_approvals_agent_tracking_4679.py).
"""

from __future__ import annotations

import subprocess
from typing import Any

import pytest
from approvals_harness import VERDICT, approvals, approved, held, labelled, note, pull
from loop_claims import build as claim_build
from loop_claims import (  # noqa: F401  (fixtures; claim_harness is autouse)
    claim_harness,
    claims,
    session_fields,
)
from test_approvals import in_project
from test_loop import loop

SERVER = "https://example.test"
LEAD, OTHER = f"{SERVER}/c/{'1' * 32}", f"{SERVER}/c/{'2' * 32}"
IMPL = "codex/gpt-5/high"  # not the verdict's family, so the verifier rule holds nothing
SESSION_IMPL = f"Impl: {IMPL} · Session: {LEAD}"
EVIDENCE = "## Evidence\n\nlog line\n"


def claimed(session: str = LEAD, record: str = "Assigned") -> str:
    return approvals.fold(f"{record}: @ann", details=f"By: loop\nPR: #7\nSession: {session}")


def issue(*, comments: tuple[str, ...] | None = None, assignee: bool = True) -> dict[str, Any]:
    """Closing issue 1, its spec approved, assigned to ann and claimed by the lead unless a test says otherwise."""
    found = approved(1, "area:web", "kind:bug")
    notes = (claimed(),) if comments is None else comments
    found["comments"]["nodes"] += [note(body) for body in notes]
    return held(found, *(["ann"] if assignee else []), events=(labelled("ann"),))


def free() -> dict[str, Any]:
    """An approved, categorised issue no one holds and no claim names: what `check build` claims."""
    return held(approved(1, "area:web", "kind:bug"), events=(labelled("ann"),))


def tracked(
    body: str = f"{EVIDENCE}\n{SESSION_IMPL}\n", assignee: bool = True, **fields: Any
) -> dict[str, Any]:
    pr = pull(reviews=(VERDICT,), body=body, **fields)
    pr["assignees"] = {"nodes": [{"login": "ann"}] if assignee else []}
    return pr


def run(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    point: str,
    pr: dict[str, Any],
    *issues: dict[str, Any],
    flags: tuple[str, ...] = (),
) -> tuple[int, str]:
    """`check <point> 7` over `pr` and its closing `issues`, in the fixture project; `build` is what a lead runs as
    building starts, `check build` (which must pass) then `loop.py claim --pr`, whose exit code it gives."""
    in_project(monkeypatch)
    pr["closingIssuesReferences"]["nodes"] = list(issues)
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    monkeypatch.setattr(approvals, "required_checks", lambda _base: {"check"})
    code = claim_build() if point == "build" else approvals.main(["check", point, "7", *flags])
    return code, capsys.readouterr().out


@pytest.fixture
def plain(monkeypatch: pytest.MonkeyPatch) -> None:
    """A repo with no session tracking: neither `session_required` nor `session_field_id`."""
    monkeypatch.setattr(loop, "session_opted_in", lambda: False)


@pytest.fixture
def opted_in(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, str]]:
    """A repo that asks for sessions."""
    monkeypatch.setattr(loop, "session_opted_in", lambda: True)
    return []


def test_a_handover_is_an_active_claim() -> None:
    kept = issue(comments=(claimed(OTHER), claimed(LEAD, "Handover")))
    assert loop.claim_record(kept) == ("Handover: @ann", LEAD)


def test_the_loop_config_opts_in_by_session_required_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """#4755: `.agents/loop.yml`'s `workflow.session_required: true` is the only opt-in; the policy holds none."""
    for found, asked in (
        ({"session_required": True}, True),
        (
            {"session_field_id": 7},
            False,
        ),  # a recorded field id names where a link is written; it requires none
        ({"session_required": False}, False),
        ({}, False),
    ):
        monkeypatch.setattr(loop, "workflow", lambda found=found: found)
        assert loop.session_opted_in() is asked


# --- claim() ---


@pytest.fixture
def link(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOOP_SESSION_URL", LEAD)


@pytest.mark.usefixtures("link")
def test_claim_records_and_sets_the_field_on_an_issue_already_assigned(
    assigned: list[tuple[Any, ...]], session_fields: list[tuple[Any, ...]]
) -> None:
    mine = held(approved(1), "loop", events=(labelled("ann"),))
    assert loop.claim(pull(), [mine]) == []
    assert assigned[0] == (
        1,
        f"Assigned: @ann\nBy: claim\nPreassigned: yes\nPR: #7\nSession: {LEAD}\n",
    )
    assert ("set", "ISSUE_1", "FIELD", LEAD) in session_fields
    assert (7, "loop", True) in assigned  # the PR gets the issue's assignee


@pytest.mark.usefixtures("link")
def test_claim_writes_nothing_again_where_an_active_claim_exists(
    assigned: list[tuple[Any, ...]],
) -> None:
    assert loop.claim(pull(), [issue()]) == []
    assert [call for call in assigned if len(call) == 2] == []


@pytest.mark.usefixtures("link")
@pytest.mark.parametrize("failing", ["comment", "assign", "field"])
def test_claim_fails_closed_when_a_write_is_refused(
    monkeypatch: pytest.MonkeyPatch, failing: str, session_fields: list[tuple[Any, ...]]
) -> None:
    refuse = subprocess.CalledProcessError(1, "gh", stderr="FORBIDDEN")

    def boom(*_args: Any, **_kwargs: Any) -> None:
        raise refuse

    target = {"comment": "comment", "assign": "assign", "field": "set_issue_field"}[failing]
    monkeypatch.setattr(loop if failing == "field" else approvals, target, boom)
    monkeypatch.setattr(
        loop, "recorded_session_field", lambda: 42
    )  # `loop.session_field_id` is set
    lines = loop.claim(pull(), [held(approved(1), events=(labelled("ann"),))])
    assert lines and all(isinstance(line, loop.Fatal) for line in lines)
    assert "FORBIDDEN" in lines[0]


@pytest.mark.usefixtures("link")
def test_claim_pr_exits_1_when_the_claim_cannot_be_written(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> None:
        raise subprocess.CalledProcessError(1, "gh", stderr="FORBIDDEN")

    monkeypatch.setattr(approvals, "comment", boom)
    monkeypatch.setattr(loop, "owner_record", lambda _pull: [])
    code, out = run(monkeypatch, capsys, "build", tracked(), free())
    assert code == 1 and "could not record the claim" in out


@pytest.mark.usefixtures("link")
def test_a_session_required_claim_pr_with_no_session_link_exits_1(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    opted_in: dict[int, str | None],
) -> None:
    monkeypatch.delenv("LOOP_SESSION_URL")
    code, out = run(monkeypatch, capsys, "build", tracked(), free())
    assert code == 1 and "names no session" in out


@pytest.mark.usefixtures("link")
def test_planning_never_writes_the_session_field(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    assigned: list[tuple[Any, ...]],
    session_fields: list[tuple[Any, ...]],
) -> None:
    in_project(monkeypatch)
    monkeypatch.setattr(approvals, "issue_node", lambda _n: issue(comments=()))
    monkeypatch.setattr(approvals, "unopened", lambda: pull())
    approvals.main(["check", "build", "--issue", "1"])
    assert [call for call in session_fields if call[0] in ("set", "rest set")] == []
    assert [call for call in assigned if len(call) == 2] == []


# --- session_link() ---


def test_session_link_takes_loop_then_omnigent_url_then_the_legacy_link(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("LOOP_SESSION_URL", "OMNIGENT_SESSION_URL", "OMNIGENT_SESSION_LINK"):
        monkeypatch.delenv(name, raising=False)
    third, second, first = f"{SERVER}/c/legacy", f"{SERVER}/c/url", f"{SERVER}/c/loop"
    monkeypatch.setenv("OMNIGENT_SESSION_LINK", third)
    assert loop.session_link() == third
    monkeypatch.setenv("OMNIGENT_SESSION_URL", second + "/")
    assert loop.session_link() == second
    monkeypatch.setenv("LOOP_SESSION_URL", first)
    assert loop.session_link() == first
    monkeypatch.setenv("LOOP_SESSION_URL", "not a link")  # a malformed one is skipped
    assert loop.session_link() == second


def test_session_link_never_falls_back_to_the_runners_primary_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("LOOP_SESSION_URL", "OMNIGENT_SESSION_URL", "OMNIGENT_SESSION_LINK"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OMNIGENT_RUNNER_PRIMARY_SESSION_ID", "manager")
    monkeypatch.setenv("RUNNER_SERVER_URL", SERVER)
    assert loop.session_link() is None


# --- the review's findings (fix round 1) ---


def early_claimed() -> dict[str, Any]:
    """Issue 1 with an early `claim`'s record (no session, no assignee) and no assignee: what `claim <issue>` leaves."""
    found = approved(1, "area:web", "kind:bug")
    found["comments"]["nodes"].append(note(approvals.fold("Assigned: @ann", details="By: claim")))
    return held(found, events=(labelled("ann"),))


def test_f1_build_assigns_the_issue_and_the_pr_after_an_early_claim_and_sets_the_field(
    monkeypatch: pytest.MonkeyPatch,
    assigned: list[tuple[Any, ...]],
    session_fields: list[tuple[Any, ...]],
) -> None:
    monkeypatch.setenv("LOOP_SESSION_URL", LEAD)
    assert loop.claim(pull(), [early_claimed()]) == []
    assert (1, "ann", True) in assigned and (7, "ann", True) in assigned
    # the early claim's record assigned no one, so the assignment made now is recorded as the loop's
    records = [call for call in assigned if len(call) == 2]
    assert len(records) == 1 and records[0][0] == 1 and "\nBy: loop\n" in records[0][1]
    assert ("set", "ISSUE_1", "FIELD", LEAD) in session_fields


def test_f1_a_policy_that_asks_for_sessions_fails_before_any_write_and_a_retry_repairs(
    monkeypatch: pytest.MonkeyPatch,
    assigned: list[tuple[Any, ...]],
    session_fields: list[tuple[Any, ...]],
) -> None:
    monkeypatch.setattr(loop, "session_opted_in", lambda: True)
    lines = loop.claim(pull(), [free()])
    assert lines and all(isinstance(line, loop.Fatal) for line in lines)
    assert "names no session" in lines[0]
    assert assigned == [] and [c for c in session_fields if c[0] in ("set", "rest set")] == []
    monkeypatch.setenv("LOOP_SESSION_URL", LEAD)  # the retry, with the link
    assert loop.claim(pull(), [free()]) == []
    assert ("set", "ISSUE_1", "FIELD", LEAD) in session_fields and (1, "ann", True) in assigned


def test_f6_a_claim_over_an_assignment_the_account_held_is_never_the_loops_to_undo() -> None:
    mine = held(approved(1), "loop", events=(labelled("ann"),))
    assert loop.claim.__doc__ and "Preassigned" in loop.claim.__doc__
    record = approvals.fold("Assigned: @loop", details="By: claim\nPreassigned: yes\nPR: #7")
    kept = {**mine, "comments": {"nodes": [*mine["comments"]["nodes"], note(record)]}}
    assert loop.assigned_by_loop(kept, "loop") is False
    plain = approvals.fold("Assigned: @loop", details="By: loop\nPR: #7")
    loops = {**mine, "comments": {"nodes": [*mine["comments"]["nodes"], note(plain)]}}
    assert loop.assigned_by_loop(loops, "loop") is True


def preassigned_issue(*comments: str) -> dict[str, Any]:
    found = held(approved(1), "ann", events=(labelled("ann"),))
    found["comments"]["nodes"] += [note(body) for body in comments]
    return found


def test_f6_an_early_claim_over_a_preassigned_issue_is_a_persons_and_release_keeps_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOOP_SESSION_URL", LEAD)
    posted: list[str] = []
    in_project(monkeypatch)
    monkeypatch.setattr(approvals, "issue_node", lambda _n: preassigned_issue())
    monkeypatch.setattr(approvals, "comment", lambda _n, body: posted.append(body))
    monkeypatch.setattr(loop, "session_field", lambda *_a: None)
    monkeypatch.setattr(approvals, "viewer", lambda: "ann")
    assert loop.claim_verb(1) == 0
    assert "Preassigned: yes" in approvals.machine(posted[0])
    # `claim --pr` finds that record and writes none: the issue's provenance stays a person's
    assert loop.assigned_by_loop(preassigned_issue(posted[0]), "ann") is False


def test_f6_an_early_claim_on_an_unassigned_issue_is_the_loops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOOP_SESSION_URL", LEAD)
    posted: list[str] = []
    in_project(monkeypatch)
    monkeypatch.setattr(approvals, "issue_node", lambda _n: held(approved(1)))
    monkeypatch.setattr(approvals, "comment", lambda _n, body: posted.append(body))
    monkeypatch.setattr(loop, "session_field", lambda *_a: None)
    monkeypatch.setattr(approvals, "viewer", lambda: "ann")
    assert loop.claim_verb(1) == 0
    assert "Preassigned" not in posted[0]


def test_f6_an_old_loop_claim_before_a_release_is_not_the_epoch_of_a_later_preassigned_one() -> (
    None
):
    old = approvals.fold("Assigned: @ann", details="By: loop\nPR: #7")
    released = approvals.fold("Released: @ann", details="By: claim")
    fresh = approvals.fold("Assigned: @ann", details="By: claim\nPreassigned: yes\nPR: #7")
    assert loop.assigned_by_loop(preassigned_issue(old, released, fresh), "ann") is False
    assert loop.assigned_by_loop(preassigned_issue(old, released), "ann") is False
    assert loop.assigned_by_loop(preassigned_issue(old), "ann") is True


# the pass-3 review's fixes (#4287): a person who assigns themselves after an early claim is never the loop's to
# unassign, and one validator picks the env link


def early_issue(*comments: str, owners: tuple[str, ...] = ()) -> dict[str, Any]:
    found = approved(1)
    found["comments"]["nodes"] += [note(body) for body in comments]
    return held(found, *owners, events=(labelled("ann"),))


def test_f13_a_person_who_assigns_themselves_after_an_early_claim_is_kept(
    monkeypatch: pytest.MonkeyPatch, assigned: list[tuple[Any, ...]]
) -> None:
    monkeypatch.setenv("LOOP_SESSION_URL", LEAD)
    early = approvals.fold("Assigned: @ann", details=f"By: claim\nSession: {LEAD}")
    person = early_issue(early, owners=("ann",))
    assert loop.claim(pull(), [person]) == []
    assert [c for c in assigned if len(c) == 2] == [] and (1, "ann", True) not in assigned
    assert loop.assigned_by_loop(person, "ann") is False


def test_f13_the_loops_own_assignment_after_an_early_claim_is_recorded_and_released(
    monkeypatch: pytest.MonkeyPatch, assigned: list[tuple[Any, ...]]
) -> None:
    monkeypatch.setenv("LOOP_SESSION_URL", LEAD)
    early = approvals.fold("Assigned: @ann", details=f"By: claim\nSession: {LEAD}")
    assert loop.claim(pull(), [early_issue(early)]) == []
    written = [c[1] for c in assigned if len(c) == 2]
    assert len(written) == 1 and (1, "ann", True) in assigned
    after = early_issue(early, written[0], owners=("ann",))
    assert loop.assigned_by_loop(after, "ann") is True
    assert loop.assigned_by_loop(early_issue(early), "ann") is False


def test_f14_session_link_a_link_the_validator_rejects_is_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in loop.SESSION_LINK_ENVS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LOOP_SESSION_URL", f"https://host:99999/c/{'1' * 32}")
    monkeypatch.setenv("OMNIGENT_SESSION_URL", OTHER)
    assert loop.session_link() == OTHER


# the pass-5 review's fix (#4287): a refused second claim record after an early claim leaves nothing assigned


def test_f16_a_refused_second_claim_record_after_an_early_claim_assigns_no_one(
    monkeypatch: pytest.MonkeyPatch, assigned: list[tuple[Any, ...]]
) -> None:
    monkeypatch.setenv("LOOP_SESSION_URL", LEAD)
    early = approvals.fold("Assigned: @ann", details=f"By: claim\nSession: {LEAD}")

    def refuse(number: int, body: str) -> None:
        raise subprocess.CalledProcessError(1, "gh", stderr="FORBIDDEN")

    monkeypatch.setattr(approvals, "comment", refuse)
    lines = loop.claim(pull(), [early_issue(early)])
    assert lines and all(isinstance(line, loop.Fatal) for line in lines)
    assert "FORBIDDEN" in lines[0]
    assert [call for call in assigned if len(call) == 3] == []  # neither the issue nor the PR
