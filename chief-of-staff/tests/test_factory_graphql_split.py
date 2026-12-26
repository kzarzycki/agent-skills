"""factory.py splits gh_repo() into smaller independent GraphQL queries (#5355)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"


@pytest.fixture
def factory(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import factory as module

    return module


def _parse_gh_graphql_cmd(cmd: list[str]) -> tuple[str, dict[str, str]]:
    """Extract the GraphQL query string and variable map from a `gh api graphql` argv."""
    assert cmd[:3] == ["gh", "api", "graphql"]
    query = None
    variables: dict[str, str] = {}
    idx = 3
    while idx < len(cmd):
        flag = cmd[idx]
        assert flag in ("-f", "-F"), f"unexpected flag {flag!r} in {cmd!r}"
        key, _, val = cmd[idx + 1].partition("=")
        if key == "query":
            query = val
        else:
            variables[key] = val
        idx += 2
    assert query is not None
    return query, variables


def _sample_responses() -> tuple[dict, dict, dict]:
    issues_data = {
        "tracked": {"nodes": [{"number": 10, "title": "Tracked epic"}]},
        "held": {"nodes": [{"number": 11, "title": "Held issue"}]},
        "repository": {
            "issues": {"nodes": [{"number": 12, "title": "Open issue"}]},
        },
    }
    open_prs_data = {
        "repository": {
            "open": {"nodes": [{"number": 20, "title": "Open PR"}]},
        },
    }
    history_data = {
        "repository": {
            "done": {"nodes": [{"number": 30, "title": "Closed issue"}]},
            "merged": {"nodes": [{"number": 31, "title": "Merged PR"}]},
            "refs": {"nodes": [{"name": "v1.0.0"}]},
        },
    }
    return issues_data, open_prs_data, history_data


def test_gh_repo_splits_into_three_independent_queries_and_merges_identically(
    factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    issues_data, open_prs_data, history_data = _sample_responses()
    payloads = [issues_data, open_prs_data, history_data]
    calls: list[tuple[str, dict[str, str]]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert kwargs.get("timeout") == 120
        calls.append(_parse_gh_graphql_cmd(cmd))
        body = json.dumps({"data": payloads[len(calls) - 1]})
        return subprocess.CompletedProcess(cmd, 0, stdout=body, stderr="")

    monkeypatch.setattr(factory.subprocess, "run", fake_run)

    result = factory.gh_repo("owner-a/repo-a")

    assert len(calls) == 3
    q_issues, v_issues = calls[0]
    q_prs, v_prs = calls[1]
    q_history, v_history = calls[2]

    assert q_issues == factory.GQL_ISSUES
    assert v_issues == {
        "o": "owner-a",
        "n": "repo-a",
        "q": (
            f"repo:owner-a/repo-a is:issue is:open label:{','.join(sorted(factory.SPEC_OK))},epic"
        ),
        "h": 'repo:owner-a/repo-a is:issue is:open label:"loop:hold"',
    }

    assert q_prs == factory.GQL_OPEN_PRS
    assert v_prs == {"o": "owner-a", "n": "repo-a"}

    assert q_history == factory.GQL_HISTORY
    assert v_history == {"o": "owner-a", "n": "repo-a"}

    assert result == {
        "issues": {**issues_data["repository"]["issues"], "capped": False},
        "open": {**open_prs_data["repository"]["open"], "capped": False},
        "done": history_data["repository"]["done"],
        "merged": history_data["repository"]["merged"],
        "refs": history_data["repository"]["refs"],
        "tracked": issues_data["tracked"],
        "held": issues_data["held"],
    }


def test_each_subquery_is_disjoint_and_never_monolithic(factory) -> None:
    assert factory.GQL_QUERIES == (factory.GQL_ISSUES, factory.GQL_OPEN_PRS, factory.GQL_HISTORY)

    for query in (factory.GQL_ISSUES, factory.GQL_OPEN_PRS):
        assert "$cursor:String" in query
        assert "after:$cursor, orderBy:{field:CREATED_AT," in query
        assert "pageInfo{hasNextPage endCursor}" in query
    assert factory.GQL_ISSUES.count("@include(if:$first)") == 2

    assert "tracked: search(type:ISSUE," in factory.GQL_ISSUES
    assert "held: search(type:ISSUE," in factory.GQL_ISSUES
    assert f"issues(states:OPEN, first:{factory.PAGE_SIZE}, after:$cursor," in factory.GQL_ISSUES
    for forbidden in (
        "open: pullRequests",
        "done: issues",
        "merged: pullRequests",
        "refs(refPrefix:",
    ):
        assert forbidden not in factory.GQL_ISSUES

    assert (
        f"open: pullRequests(states:OPEN, first:{factory.PAGE_SIZE}, after:$cursor,"
        in factory.GQL_OPEN_PRS
    )
    assert "comments(last:30)" in factory.GQL_OPEN_PRS
    assert "statusCheckRollup" in factory.GQL_OPEN_PRS
    for forbidden in (
        "search(type:ISSUE,",
        "issues(states:OPEN",
        "done: issues",
        "merged: pullRequests",
        "refs(refPrefix:",
    ):
        assert forbidden not in factory.GQL_OPEN_PRS

    assert "done: issues(states:CLOSED, first:100" in factory.GQL_HISTORY
    assert "merged: pullRequests(states:MERGED, first:100" in factory.GQL_HISTORY
    assert 'refs(refPrefix:"refs/tags/", first:10' in factory.GQL_HISTORY
    for forbidden in ("search(type:ISSUE,", "issues(states:OPEN", "open: pullRequests"):
        assert forbidden not in factory.GQL_HISTORY


@pytest.mark.parametrize("fail_idx", [0, 1, 2])
def test_gh_repo_propagates_nonzero_exit_from_any_subquery(
    factory, monkeypatch: pytest.MonkeyPatch, fail_idx: int
) -> None:
    payloads = list(_sample_responses())
    seen = 0

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        nonlocal seen
        idx = seen
        seen += 1
        if idx == fail_idx:
            return subprocess.CompletedProcess(
                cmd, 1, stdout="", stderr=f"gh: sub-query {fail_idx} failed"
            )
        return subprocess.CompletedProcess(
            cmd, 0, stdout=json.dumps({"data": payloads[idx]}), stderr=""
        )

    monkeypatch.setattr(factory.subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match=f"gh: sub-query {fail_idx} failed"):
        factory.gh_repo("owner-a/repo-a")

    # Short-circuits immediately without issuing later sub-queries.
    assert seen == fail_idx + 1


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (
            {"data": None, "errors": [{"message": "Resource limits for this query exceeded"}]},
            "Resource limits for this query exceeded",
        ),
        (
            {
                "data": {"repository": None},
                "errors": [{"message": "Could not resolve to a Repository"}],
            },
            "Could not resolve to a Repository",
        ),
    ],
)
def test_gh_repo_propagates_graphql_error_payload(
    factory, monkeypatch: pytest.MonkeyPatch, response: dict, expected: str
) -> None:
    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(response), stderr="")

    monkeypatch.setattr(factory.subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match=expected):
        factory.gh_repo("owner-a/repo-a")


def test_gh_repo_truncates_long_stderr_and_falls_back_to_stdout(
    factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    long_err = "E" * 260

    def fake_long(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr=long_err)

    monkeypatch.setattr(factory.subprocess, "run", fake_long)
    with pytest.raises(RuntimeError) as exc_info:
        factory.gh_repo("owner-a/repo-a")
    assert str(exc_info.value) == "E" * 200

    def fake_stdout_only(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 1, stdout="stdout error detail", stderr="")

    monkeypatch.setattr(factory.subprocess, "run", fake_stdout_only)
    with pytest.raises(RuntimeError, match="stdout error detail"):
        factory.gh_repo("owner-a/repo-a")
