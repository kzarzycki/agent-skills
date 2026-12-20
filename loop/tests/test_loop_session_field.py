"""loop.py's claim() names the lead's Omnigent session: a `Session:` line in the `Assigned:` record and the issue's
optional `Session` issue field (#2324). An account without the field claims as before, for one lookup and one line.
The claim, the field and `session-field` (once `check setup`'s note and record) moved from the gatekeeper with their
records unchanged (#4679)."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest
from approvals_harness import approvals, approved, held, labelled, note, pull, specced
from loop_claims import build as claim_build
from loop_claims import (  # noqa: F401  (fixtures; claim_harness is autouse)
    claim_harness,
    claims,
    session_fields,
)
from test_approvals import assigned_event, in_project
from test_loop import loop

SERVER, LEAD, WORKER = "https://example.test", "lead-session", "worker-session"
LINK = f"{SERVER}/c/{LEAD}"


@pytest.fixture
def omnigent(monkeypatch: pytest.MonkeyPatch) -> None:
    """A lead's run under Omnigent: the session link it was given (the runner's primary session names no lead, #4287)."""
    monkeypatch.setenv("OMNIGENT_SESSION_LINK", LINK)


def free(number: int) -> dict[str, Any]:
    """An approved issue no one holds, its spec approved by ann."""
    return held(approved(number), events=(labelled("ann"),))


@pytest.mark.usefixtures("omnigent")
def test_the_claim_names_the_lead_s_session_in_its_record_and_the_issue_field(
    assigned: list[tuple[Any, ...]], session_fields: list[tuple[Any, ...]]
) -> None:
    assert loop.claim(pull(), [free(1)]) == []
    assert assigned == [
        (1, f"Assigned: @ann\nBy: loop\nPR: #7\nSession: {LINK}\n"),
        (1, "ann", True),
        (7, "ann", True),
    ]
    assert session_fields == [("lookup", 1, "Session"), ("set", "ISSUE_1", "FIELD", LINK)]


def test_outside_omnigent_the_record_and_the_field_are_as_before(
    assigned: list[tuple[Any, ...]], session_fields: list[tuple[Any, ...]]
) -> None:
    assert loop.claim(pull(), [free(1)]) == []
    assert assigned[0] == (1, "Assigned: @ann\nBy: loop\nPR: #7\n")
    assert session_fields == []


@pytest.mark.usefixtures("omnigent")
def test_a_worker_s_claim_names_its_lead_not_itself(
    monkeypatch: pytest.MonkeyPatch,
    assigned: list[tuple[Any, ...]],
    session_fields: list[tuple[Any, ...]],
) -> None:
    monkeypatch.setenv("OMNIGENT_SESSION_ID", WORKER)  # the child's own id, beside its lead's
    assert loop.claim(pull(), [free(1)]) == []
    assert assigned[0][1].endswith(f"Session: {LINK}\n")
    assert session_fields[-1] == ("set", "ISSUE_1", "FIELD", LINK)
    assert WORKER not in repr((assigned, session_fields))


@pytest.mark.usefixtures("omnigent")
def test_a_refused_field_write_is_one_line_and_never_blocks_the_claim(
    monkeypatch: pytest.MonkeyPatch, assigned: list[tuple[Any, ...]]
) -> None:
    def refuse(issue: str, field: str, text: str) -> None:
        raise subprocess.CalledProcessError(1, "gh", stderr="FORBIDDEN")

    monkeypatch.setattr(loop, "set_issue_field", refuse)
    assert loop.claim(pull(), [free(1)]) == [
        "#1: could not set the `Session` field (FORBIDDEN); its `Assigned:` record names the session"
    ]
    assert (1, "ann", True) in assigned and (7, "ann", True) in assigned


@pytest.mark.usefixtures("omnigent")
def test_an_account_without_the_field_claims_for_one_lookup_and_one_line(
    monkeypatch: pytest.MonkeyPatch,
    assigned: list[tuple[Any, ...]],
    session_fields: list[tuple[Any, ...]],
) -> None:
    monkeypatch.setattr(
        loop,
        "issue_field",
        lambda number, name: (
            session_fields.append(("lookup", number, name)) or (None, f"ISSUE_{number}")
        ),
    )
    lines = loop.claim(pull(), [free(1), free(2)])
    assert lines == [
        (
            "no issue's `Session` field set (the account has no `Session` issue field); the `Assigned:` record"
            f" names the session. {loop.SESSION_STEPS}"
        )
    ]
    assert "Field name `Session`, Field type Text" in loop.SESSION_STEPS
    assert session_fields == [
        ("lookup", 1, "Session")
    ]  # one lookup a run, no write, whatever the issues
    assert [call for call in assigned if len(call) == 2] == [
        (1, f"Assigned: @ann\nBy: loop\nPR: #7\nSession: {LINK}\n"),
        (2, f"Assigned: @ann\nBy: loop\nPR: #7\nSession: {LINK}\n"),
    ]
    assert {(1, "ann", True), (2, "ann", True), (7, "ann", True)} <= set(assigned)
    assert loop.claim(pull(), [free(3)]) == []  # said once a run, and asked no more
    assert session_fields == [("lookup", 1, "Session")]


@pytest.mark.usefixtures("omnigent")
def test_claim_pr_exits_0_where_the_account_lacks_the_field(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    assigned: list[tuple[Any, ...]],
    session_fields: list[tuple[Any, ...]],
) -> None:
    in_project(monkeypatch)
    monkeypatch.setattr(
        loop, "owner_record", lambda _pull: []
    )  # the `Owner:` record is its own test's
    monkeypatch.setattr(loop, "issue_field", lambda number, name: (None, f"ISSUE_{number}"))
    pr = pull()
    pr["closingIssuesReferences"]["nodes"] = [held(specced(1, "kind:bug"))]
    monkeypatch.setattr(approvals, "pull_request", lambda _pr: pr)
    assert claim_build() == 0
    assert "the account has no `Session` issue field" in capsys.readouterr().out
    assert (1, "loop", True) in assigned
    assert [call for call in session_fields if call[0] == "set"] == []


@pytest.mark.usefixtures("omnigent")
def test_where_graphql_is_refused_rest_finds_the_field_once_and_writes_it(
    monkeypatch: pytest.MonkeyPatch, session_fields: list[tuple[Any, ...]]
) -> None:
    monkeypatch.setattr(approvals.github, "_rest_only", True)
    assert loop.claim(pull(), [free(1), free(2)]) == []
    assert session_fields == [
        ("rest exists", "Session"),
        ("rest id", "Session"),
        ("rest set", 1, 42, LINK),
        ("rest set", 2, 42, LINK),
    ]


@pytest.mark.usefixtures("omnigent")
def test_a_graphql_refusal_mid_run_falls_back_to_rest(
    monkeypatch: pytest.MonkeyPatch, session_fields: list[tuple[Any, ...]]
) -> None:
    def refuse(number: int, name: str) -> tuple[str | None, str]:
        raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 403: Forbidden")

    monkeypatch.setattr(loop, "issue_field", refuse)
    assert loop.claim(pull(), [free(1)]) == []
    assert session_fields[-1] == ("rest set", 1, 42, LINK)


@pytest.mark.usefixtures("omnigent")
def test_over_rest_an_account_without_the_field_pays_one_lookup(
    monkeypatch: pytest.MonkeyPatch, session_fields: list[tuple[Any, ...]]
) -> None:
    monkeypatch.setattr(approvals.github, "_rest_only", True)
    monkeypatch.setattr(
        loop,
        "rest_has_issue_field",
        lambda name: session_fields.append(("rest exists", name)) and False,
    )
    [line] = loop.claim(pull(), [free(1), free(2)])
    assert line.startswith(
        "no issue's `Session` field set (the account has no `Session` issue field)"
    )
    assert session_fields == [("rest exists", "Session")]


@pytest.mark.usefixtures("omnigent")
def test_over_rest_a_field_no_issue_carries_yet_is_one_line(
    monkeypatch: pytest.MonkeyPatch, session_fields: list[tuple[Any, ...]]
) -> None:
    monkeypatch.setattr(approvals.github, "_rest_only", True)
    monkeypatch.setattr(loop, "rest_issue_field_id", lambda name: None)
    [line] = loop.claim(pull(), [free(1), free(2)])
    assert "REST names the `Session` field's id only once an issue carries a value" in line
    assert [call for call in session_fields if call[0] == "rest set"] == []


def test_session_field_names_a_missing_field_with_github_s_steps_and_exits_0(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(approvals, "project", lambda: (None, ""))
    monkeypatch.setattr(loop, "rest_has_issue_field", lambda name: False)
    monkeypatch.setattr(
        loop, "record_session_field", lambda _root: []
    )  # its own test writes a tmp policy
    assert loop.main(["session-field"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [
        (
            "setup: the account has no `Session` issue field (optional), so a claim's `Assigned:` record alone"
            " names the lead's Omnigent session."
        ),
        loop.SESSION_STEPS,
    ]
    monkeypatch.setattr(loop, "rest_has_issue_field", lambda name: True)
    assert loop.main(["session-field"]) == 0
    assert "Session" not in capsys.readouterr().out
    # `check setup` names the field no more: a team with no sessions never hears of it
    assert not hasattr(approvals, "session_notice") and not hasattr(
        approvals, "record_session_field"
    )


@pytest.mark.usefixtures("omnigent")
def test_a_failed_lookup_is_one_line_and_never_blocks_the_claim(
    monkeypatch: pytest.MonkeyPatch, assigned: list[tuple[Any, ...]]
) -> None:
    def fail(number: int, name: str) -> tuple[str | None, str]:
        raise subprocess.CalledProcessError(
            1, "gh", stderr="Field 'issueFields' doesn't exist on type 'Repository'"
        )

    monkeypatch.setattr(loop, "issue_field", fail)
    assert loop.claim(pull(), [free(1), free(2)]) == [
        (
            "no issue's `Session` field set (Field 'issueFields' doesn't exist on type 'Repository'); the"
            " `Assigned:` record names the session"
        )
    ]
    assert {(1, "ann", True), (2, "ann", True)} <= set(assigned)


def test_the_session_line_leaves_the_record_the_loop_s_own() -> None:
    body = approvals.fold(f"{loop.ASSIGNED}ann", details=f"By: loop\nPR: #7\nSession: {LINK}")
    issue = held(
        {**approved(1), "comments": {"totalCount": 1, "nodes": [note(body)]}},
        "ann",
        events=(assigned_event("ann", "2099-01-01T00:00:00Z"),),
    )
    assert loop.assigned_by_loop(issue, "ann")


POLICY_TEXT = "spec:\n  auto: true\n\nloop:\n  cap: 3\n\nchecks:\n  gate: make check\n"


@pytest.mark.usefixtures("omnigent")
def test_a_recorded_id_sets_the_field_over_rest_where_no_issue_holds_a_value_yet(
    monkeypatch: pytest.MonkeyPatch, session_fields: list[tuple[Any, ...]]
) -> None:
    """A cloud claim: GraphQL refused, REST names no id (no issue carries a value), the policy records one."""
    monkeypatch.setattr(approvals.github, "_rest_only", True)
    monkeypatch.setattr(loop, "rest_issue_field_id", lambda name: None)
    recorded = POLICY_TEXT.replace("cap: 3\n", "cap: 3\n  session_field_id: 77\n")
    monkeypatch.setattr(approvals, "project", lambda: (None, approvals.Policy(recorded)))
    assert loop.claim(pull(), [free(1), free(2)]) == []
    assert session_fields == [("rest set", 1, 77, LINK), ("rest set", 2, 77, LINK)]


@pytest.mark.usefixtures("omnigent")
def test_without_a_recorded_id_a_cloud_claim_is_as_before(
    monkeypatch: pytest.MonkeyPatch, session_fields: list[tuple[Any, ...]]
) -> None:
    monkeypatch.setattr(approvals.github, "_rest_only", True)
    monkeypatch.setattr(loop, "rest_issue_field_id", lambda name: None)
    monkeypatch.setattr(approvals, "project", lambda: (None, approvals.Policy(POLICY_TEXT)))
    [line] = loop.claim(pull(), [free(1)])
    assert "REST names the `Session` field's id only once an issue carries a value" in line
    assert [call for call in session_fields if call[0] == "rest set"] == []


def test_the_policy_s_session_field_id_is_read_from_the_loop_section(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = approvals.Policy(POLICY_TEXT.replace("cap: 3\n", "cap: 3\n  session_field_id: 9\n"))
    monkeypatch.setattr(approvals, "project", lambda: (None, text))
    assert loop.recorded_session_field() == 9
    monkeypatch.setattr(approvals, "project", lambda: (None, approvals.Policy(POLICY_TEXT)))
    assert loop.recorded_session_field() is None


def test_session_field_finds_the_field_and_writes_its_id_to_the_loop_config(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Any
) -> None:
    """#4755: the id is the loop's workflow setting, written to .agents/loop.yml's `workflow:`, never the policy."""
    policy = tmp_path / approvals.POLICY
    policy.write_text(POLICY_TEXT, encoding="utf-8")
    config = tmp_path / ".agents" / "loop.yml"
    config.parent.mkdir()
    config.write_text("backend: omnigent\n", encoding="utf-8")
    monkeypatch.setattr(approvals, "toplevel", lambda: tmp_path)
    monkeypatch.setattr(approvals, "project", lambda: (None, approvals.Policy(policy.read_text())))
    monkeypatch.setattr(loop, "rest_has_issue_field", lambda name: True)
    monkeypatch.setattr(loop, "issue_field_database_id", lambda name: 42)  # GraphQL answers
    monkeypatch.setattr(loop, "rest_issue_field_id", lambda name: None)  # no issue holds a value
    assert loop.main(["session-field"]) == 0
    assert "recorded the `Session` field's id 42" in capsys.readouterr().out
    assert "workflow:\n  session_field_id: 42" in config.read_text()
    assert config.read_text().startswith("backend: omnigent\n")
    assert policy.read_text() == POLICY_TEXT
    assert loop.recorded_session_field() == 42
    assert loop.main(["session-field"]) == 0  # recorded: nothing more to write
    assert config.read_text().count("session_field_id: 42") == 1


def test_session_field_falls_back_to_rest_when_graphql_gives_no_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    policy = tmp_path / approvals.POLICY
    policy.write_text(POLICY_TEXT, encoding="utf-8")
    config = tmp_path / ".agents" / "loop.yml"
    monkeypatch.setattr(approvals, "toplevel", lambda: tmp_path)
    monkeypatch.setattr(approvals, "project", lambda: (None, approvals.Policy(policy.read_text())))

    def refuse(name: str) -> int | None:
        raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 403: Forbidden")

    monkeypatch.setattr(loop, "issue_field_database_id", refuse)
    monkeypatch.setattr(loop, "rest_issue_field_id", lambda name: 5)
    assert loop.record_session_field(tmp_path)
    assert (
        config.read_text()
        == "workflow:\n  session_field_id: 5   # the `Session` issue field's REST id\n"
    )
    config.unlink()
    monkeypatch.setattr(loop, "rest_issue_field_id", lambda name: None)
    [line] = loop.record_session_field(tmp_path)
    assert "no issue carries a `Session` value yet" in line


@pytest.mark.usefixtures("omnigent")
def test_a_claim_on_an_issue_the_viewer_already_holds_records_and_sets_the_field(
    assigned: list[tuple[Any, ...]], session_fields: list[tuple[Any, ...]]
) -> None:
    """The issue is assigned to the account running the loop, but no `Assigned:` record exists yet (#4287)."""
    mine = held(approved(1), "loop", events=(labelled("ann"),))
    assert loop.claim(pull(), [mine]) == []
    assert assigned[0] == (
        1,
        f"Assigned: @ann\nBy: claim\nPreassigned: yes\nPR: #7\nSession: {LINK}\n",
    )
    assert ("set", "ISSUE_1", "FIELD", LINK) in session_fields


@pytest.mark.usefixtures("omnigent")
def test_the_claim_verb_sets_the_field_and_fails_where_a_recorded_field_cannot_be_set(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    assigned: list[tuple[Any, ...]],
    session_fields: list[tuple[Any, ...]],
) -> None:
    in_project(monkeypatch)
    monkeypatch.setattr(approvals, "viewer", lambda: "owner")
    monkeypatch.setattr(approvals, "issue_node", lambda _n: approved(1, "area:web", "kind:bug"))
    assert loop.main(["claim", "1"]) == 0
    assert ("set", "ISSUE_1", "FIELD", LINK) in session_fields
    assert "#1: claimed" in capsys.readouterr().out

    def refuse(issue: str, field: str, text: str) -> None:
        raise subprocess.CalledProcessError(1, "gh", stderr="FORBIDDEN")

    monkeypatch.setattr(loop, "set_issue_field", refuse)
    monkeypatch.setattr(loop, "recorded_session_field", lambda: 42)  # `loop.session_field_id`
    assert loop.main(["claim", "1"]) == 1
    assert "FORBIDDEN" in capsys.readouterr().out


@pytest.mark.usefixtures("omnigent")
def test_planning_verbs_never_write_the_session_field(
    monkeypatch: pytest.MonkeyPatch,
    session_fields: list[tuple[Any, ...]],
    assigned: list[tuple[Any, ...]],
) -> None:
    """`approve spec` and `check build --issue` plan; only `claim` and `claim --pr` set the field (#4287)."""
    in_project(monkeypatch)
    monkeypatch.setattr(approvals, "comment", lambda _n, _body: None)
    monkeypatch.setattr(approvals, "label", lambda _n, _name, add: None)
    monkeypatch.setattr(approvals, "issue_node", lambda _n: specced(1, "kind:bug", "needs-owner"))
    assert approvals.main(["approve", "spec", "1"]) == 0
    monkeypatch.setattr(approvals, "unopened", lambda: pull())
    approvals.main(["check", "build", "--issue", "1"])
    assert [call for call in session_fields if call[0] in ("set", "rest set")] == []
    assert assigned == []


POLICIES = {"session_required": "loop:\n  session_required: true\n"}
FIELD_ONLY = "loop:\n  session_field_id: 42\n"  # names the write target; requires no session URL


# `loop.session_field_id` and `loop.session_required` are two settings: the field id is where a session link is written
# when a run has one, and only `session_required: true` makes a run without one fail (#4287)


def pinned_field(monkeypatch: pytest.MonkeyPatch) -> approvals.Policy:
    monkeypatch.setattr(loop, "recorded_session_field", lambda: 42)
    return approvals.Policy(FIELD_ONLY)


def test_a_field_id_without_session_required_lets_a_local_runner_claim_with_no_link(
    monkeypatch: pytest.MonkeyPatch,
    assigned: list[tuple[Any, ...]],
    session_fields: list[tuple[Any, ...]],
) -> None:
    policy = pinned_field(monkeypatch)
    assert loop.claim(pull(), [free(1)], policy) == []
    assert assigned == [
        (1, "Assigned: @ann\nBy: loop\nPR: #7\n"),
        (1, "ann", True),
        (7, "ann", True),
    ]
    assert [c for c in session_fields if c[0] == "set"] == []


@pytest.mark.usefixtures("omnigent")
def test_a_field_id_without_session_required_writes_the_link_where_a_run_has_one(
    monkeypatch: pytest.MonkeyPatch,
    assigned: list[tuple[Any, ...]],
    session_fields: list[tuple[Any, ...]],
) -> None:
    policy = pinned_field(monkeypatch)
    assert loop.claim(pull(), [free(1)], policy) == []
    assert assigned[0] == (1, f"Assigned: @ann\nBy: loop\nPR: #7\nSession: {LINK}\n")
    assert ("set", "ISSUE_1", "FIELD", LINK) in session_fields
    owners: list[tuple[int, str]] = []
    monkeypatch.setattr(approvals, "comment", lambda number, body: owners.append((number, body)))
    assert loop.owner_record(pull()) == []
    assert owners == [(7, f"Owner: {LINK}\n")]

    def refuse(issue: str, field: str, text: str) -> None:
        raise subprocess.CalledProcessError(1, "gh", stderr="FORBIDDEN")

    monkeypatch.setattr(loop, "set_issue_field", refuse)
    lines = loop.claim(pull(), [free(2)], policy)
    assert lines and all(
        isinstance(line, loop.Fatal) for line in lines
    )  # the named field must be set


def test_session_required_refuses_a_claim_with_no_link_before_any_write(
    monkeypatch: pytest.MonkeyPatch,
    assigned: list[tuple[Any, ...]],
    session_fields: list[tuple[Any, ...]],
) -> None:
    monkeypatch.setattr(loop, "recorded_session_field", lambda: None)
    policy = approvals.Policy(POLICIES["session_required"])
    lines = loop.claim(pull(), [free(1)], policy)
    assert lines and all(isinstance(line, loop.Fatal) for line in lines)
    assert "`workflow.session_required`" in lines[0]
    assert assigned == [] and [c for c in session_fields if c[0] == "set"] == []
