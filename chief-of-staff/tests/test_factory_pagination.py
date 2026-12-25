"""factory.py reads every open issue and open PR by cursor pagination (#5389)."""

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


def fake_github(factory, monkeypatch, issues: list[int], prs: list[int], size: int = 50):
    """A `gh api graphql` that serves the two open lists `size` at a time; returns each call's (query, variables)."""
    calls: list[tuple[str, dict[str, str]]] = []

    def connection(query, numbers, cursor):
        # like GitHub: only what the query asks for comes back, and only a query that passes the cursor on moves
        start = int(cursor or 0) if "after:$cursor" in query else 0
        page = {"nodes": [{"number": n} for n in numbers[start : start + size]]}
        if "pageInfo{hasNextPage endCursor}" in query:
            more = start + size < len(numbers)
            page["pageInfo"] = {"hasNextPage": more, "endCursor": str(start + size)}
        return page

    def run(cmd, **kwargs):
        args = dict(a.split("=", 1) for a in cmd[4::2])
        query = args.pop("query")
        calls.append((query, args))
        if query == factory.GQL_ISSUES:
            data = {"repository": {"issues": connection(query, issues, args.get("cursor"))}}
            if args.get("first") != "false":
                data |= {"tracked": {"nodes": [{"number": 1}]}, "held": {"nodes": []}}
        elif query == factory.GQL_OPEN_PRS:
            data = {"repository": {"open": connection(query, prs, args.get("cursor"))}}
        else:
            data = {"repository": {"done": {"nodes": []}}}
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"data": data}), stderr="")

    monkeypatch.setattr(factory.subprocess, "run", run)
    return calls


def cursors(calls, query):
    return [args.get("cursor") for q, args in calls if q == query]


def numbers(connection):
    return [n["number"] for n in connection["nodes"]]


@pytest.mark.parametrize(
    "count, after",
    [
        (0, [None]),
        (7, [None]),
        (50, [None]),
        (61, [None, "50"]),
        (130, [None, "50", "100"]),
    ],
)
@pytest.mark.parametrize("key", ["issues", "open"])
def test_every_open_item_is_read_one_call_a_page(factory, monkeypatch, key, count, after) -> None:
    items = list(range(100, 100 + count))
    lists = {"issues": [], "open": []} | {key: items}
    calls = fake_github(factory, monkeypatch, lists["issues"], lists["open"])

    result = factory.gh_repo("owner-a/repo-a")

    query = factory.GQL_ISSUES if key == "issues" else factory.GQL_OPEN_PRS
    assert numbers(result[key]) == items
    assert result[key]["capped"] is False
    assert cursors(calls, query) == after
    assert len(calls) == 3 + len(after) - 1


def test_the_searches_are_asked_on_the_first_issue_page_only(factory, monkeypatch) -> None:
    calls = fake_github(factory, monkeypatch, list(range(130)), [])

    result = factory.gh_repo("owner-a/repo-a")

    assert [a.get("first") for q, a in calls if q == factory.GQL_ISSUES] == [None, "false", "false"]
    assert result["tracked"] == {"nodes": [{"number": 1}]}
    assert result["held"] == {"nodes": []}


@pytest.mark.parametrize("count, capped", [(6, False), (7, True)])
@pytest.mark.parametrize("key", ["issues", "open"])
def test_the_page_bound_marks_the_list_capped(factory, monkeypatch, key, count, capped) -> None:
    monkeypatch.setattr(factory, "MAX_PAGES", 3)
    items = list(range(count))
    lists = {"issues": [], "open": []} | {key: items}
    calls = fake_github(factory, monkeypatch, lists["issues"], lists["open"], size=2)

    result = factory.gh_repo("owner-a/repo-a")

    assert numbers(result[key]) == items[:6]
    assert result[key]["capped"] is capped
    assert len(calls) == 5


def test_an_item_that_moves_between_pages_is_listed_once(factory, monkeypatch) -> None:
    fake_github(factory, monkeypatch, [], [1, 2, 2, 3], size=2)

    assert numbers(factory.gh_repo("owner-a/repo-a")["open"]) == [1, 2, 3]


def test_the_pages_come_back_newest_update_first(factory, monkeypatch) -> None:
    def run(cmd, **kwargs):
        args = dict(a.split("=", 1) for a in cmd[4::2])
        first = "cursor" not in args
        nodes = [{"number": 1 if first else 2, "updatedAt": f"2026-01-0{1 if first else 2}"}]
        page = {"nodes": nodes, "pageInfo": {"hasNextPage": first, "endCursor": "1"}}
        query = cmd[4].removeprefix("query=")
        key = {factory.GQL_ISSUES: "issues", factory.GQL_OPEN_PRS: "open"}.get(query, "done")
        data = {"repository": {key: page}, "tracked": {}, "held": {}}
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"data": data}), stderr="")

    monkeypatch.setattr(factory.subprocess, "run", run)

    assert numbers(factory.gh_repo("owner-a/repo-a")["open"]) == [2, 1]


def test_a_failing_later_page_fails_the_repo(factory, monkeypatch) -> None:
    fake_github(factory, monkeypatch, [], list(range(61)))
    served = factory.subprocess.run

    def run(cmd, **kwargs):
        if "cursor=50" in cmd:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="gh: page 2 failed")
        return served(cmd, **kwargs)

    monkeypatch.setattr(factory.subprocess, "run", run)

    with pytest.raises(RuntimeError, match="page 2 failed"):
        factory.gh_repo("owner-a/repo-a")
