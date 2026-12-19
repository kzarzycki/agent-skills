"""The GitHub adapter's issue-field calls (github_adapter.py): over REST it checks a field exists, finds its id and
writes its value; over GraphQL it reads a field and the issue's id in one query, writes its text and reads its database
id. engineering-loop's claim sets the `Session` field through them (loop/tests/test_loop_session_field.py, #4679),
and the omnigent-agents supervisor does too."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest
from approvals_harness import approvals

LINK = "https://example.test/c/lead-session"


def test_the_rest_adapter_checks_finds_and_writes_the_field(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[tuple[str, ...], str | None]] = []
    issues = [
        {"issue_field_values": []},
        {"issue_field_values": [{"issue_field_id": 7, "issue_field_name": "Session"}]},
    ]

    def gh(*args: str, data: str | None = None) -> str:
        calls.append((args, data))
        if "issue_field_values=session:-" in args:
            return "[]"
        if "issue_field_values=nothing-here:-" in args:
            raise subprocess.CalledProcessError(1, "gh", stderr="gh: Validation Failed (HTTP 422)")
        return json.dumps(issues)

    monkeypatch.setattr(approvals.github, "gh", gh)
    assert approvals.github.rest_has_issue_field("Session")
    assert not approvals.github.rest_has_issue_field("Nothing here")
    assert approvals.github.rest_issue_field_id("Session") == 7
    assert approvals.github.rest_issue_field_id("Owner") is None
    approvals.github.rest_set_issue_field(1, 7, LINK)
    args, data = calls[-1]
    assert ("-X", "POST") == args[
        1:3
    ] and "repos/{owner}/{repo}/issues/1/issue-field-values" in args
    assert json.loads(data or "") == {"issue_field_values": [{"field_id": 7, "value": LINK}]}


def test_the_adapter_reads_the_field_and_the_issue_in_one_query_and_writes_its_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []
    fields = [{}, {"id": "IF_other", "name": "Priority"}, {"id": "IF_session", "name": "Session"}]

    def gh(*args: str, **_kw: Any) -> str:
        calls.append(args)
        if "setIssueFieldValue" in " ".join(args):
            return ""
        repository = {"issueFields": {"nodes": fields}, "issue": {"id": "I_1"}}
        return json.dumps({"data": {"repository": repository}})

    monkeypatch.setattr(approvals.github, "gh", gh)
    assert approvals.github.issue_field(1, "Session") == ("IF_session", "I_1")
    assert approvals.github.issue_field(1, "Owner") == (None, "I_1")
    [query] = [arg for arg in calls[0] if arg.startswith("query=")]
    assert "issueFields(first: 100)" in query and "issue(number: $n) { id }" in query
    approvals.github.set_issue_field("I_1", "IF_session", LINK)
    write = calls[-1]
    assert "issueFields: [{fieldId: $field, textValue: $text}]" in " ".join(write)
    assert {"issue=I_1", "field=IF_session", f"text={LINK}"} <= set(write)


def test_the_adapter_reads_the_field_s_database_id_over_graphql(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nodes = [
        {},
        {"name": "Priority", "fullDatabaseId": "1"},
        {"name": "Session", "fullDatabaseId": "50381584"},
    ]
    monkeypatch.setattr(
        approvals.github,
        "gh",
        lambda *_a, **_k: json.dumps({"data": {"repository": {"issueFields": {"nodes": nodes}}}}),
    )
    assert approvals.github.issue_field_database_id("Session") == 50381584
    assert approvals.github.issue_field_database_id("Owner") is None
