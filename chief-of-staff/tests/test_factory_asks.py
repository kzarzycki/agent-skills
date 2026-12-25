"""#5285: the Factory Dashboard counts open asks only, and lists parked `loop:hold` issues outside that count."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
NOW = 1_700_000_000.0


@pytest.fixture
def factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    sys.path.insert(0, str(SCRIPTS))
    import cos_values
    import factory as module

    monkeypatch.delenv("RUNNER_SERVER_URL", raising=False)
    (tmp_path / "cos.yml").write_text("server: https://a.invalid\ndashboard:\n  repos: {o/a: a}\n")
    module.configure(cos_values.load(home=tmp_path))
    monkeypatch.setattr(module.factory_asks, "BACKOFF", module.factory_asks.Backoff())
    return module


def ask(**k: Any) -> dict:
    return {"id": "a1", "kind": "owner_step", "urgency": "normal", "blocked_ref": "o/a#941", **k}


def repo(**k: Any) -> dict:
    return {"repo": "a", "full": "o/a", "prs": [], "issues": [], "merged": [], **k}


def issue(number: int, *labels: str) -> dict:
    return {
        "number": number,
        "title": f"t{number}",
        "labels": list(labels),
        "url": "u",
        "sessions": [],
    }


def pr(number: int, hold: bool = True, closes: tuple = (), claim: str = "claimed") -> dict:
    return {
        "number": number,
        "title": f"p{number}",
        "url": "u",
        "hold": hold,
        "issues": list(closes),
        "claim": claim,
        "sessions": [],
    }


def queue(factory, asks: list, repos: list) -> dict:
    return factory.build_action_queue([], repos, asks, [], {}, NOW)


def test_needs_you_counts_open_asks_not_needs_owner_labels(factory) -> None:
    held = {**issue(7, "needs-owner"), "needs_owner": True, "stage": "Idea"}
    assert queue(factory, [], [repo(issues=[held])])["asks"] == []
    [row] = queue(factory, [ask(kind="decision", blocked_ref="o/a#7")], [repo(issues=[held])])[
        "asks"
    ]
    assert (row["kind"], row["title"]) == ("decision", "#7 t7")


def test_urgent_asks_come_first_then_the_longest_waiting(factory) -> None:
    asks = [
        ask(id="new", opened="2023-11-14T22:00:00Z"),
        ask(id="old", opened="2023-11-01T00:00:00Z"),
        ask(id="hot", urgency="urgent", opened="2023-11-14T23:00:00Z"),
    ]
    rows = queue(factory, asks, [repo()])["asks"]
    assert [r["id"] for r in rows] == ["hot", "old", "new"]
    assert rows[1]["created_at"] == factory.ts("2023-11-01T00:00:00Z")


def test_an_approval_on_a_merged_pr_is_dropped_at_once(factory) -> None:
    merged = repo(merged=[{"number": 941}])
    assert queue(factory, [ask(kind="approval")], [merged])["asks"] == []
    assert queue(factory, [ask(done_check="github_pr_closed")], [merged])["asks"] == []
    assert len(queue(factory, [ask()], [merged])["asks"]) == 1  # a step owed after the merge stays


def test_a_done_owner_step_closes_and_the_count_drops_while_the_issue_stays_open(
    factory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    done = {"yes": False}
    still_open = [ask(done_check="github_secret:TOKEN"), ask(id="a2", blocked_ref="o/a#2")]

    def ask_py(verb: str, repo_name: str, home: Path):
        if verb == "list":  # as ask.py does: a done ask stays listed until a check closes it
            return list(still_open)
        closed = [a for a in still_open if done["yes"] and a["id"] == "a1"]
        still_open[:] = [a for a in still_open if a not in closed]
        return {"closed": closed, "open": list(still_open)}

    monkeypatch.setattr(factory.factory_asks, "ask_py", ask_py)
    repos = [repo(issues=[issue(941), issue(2)])]

    def shown(now: float, reconcile: bool = True) -> list[str]:
        asks = factory.factory_asks.github_asks(["o/a"], tmp_path, now, reconcile, {}, {})
        return sorted(a["id"] for a in queue(factory, asks, repos)["asks"])

    assert shown(NOW) == ["a1", "a2"]
    done["yes"] = True
    assert shown(NOW + 61, reconcile=False) == ["a1", "a2"]  # listing alone closes nothing
    assert shown(NOW + 61) == ["a2"]
    assert [i["number"] for i in repos[0]["issues"]] == [941, 2]


def test_github_asks_are_still_collected_when_omnigent_fails(
    factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*a: Any) -> None:
        raise OSError("omnigent is down")

    monkeypatch.setattr(factory, "collect_omnigent", down)
    monkeypatch.setattr(factory, "limits", lambda *a: {})
    monkeypatch.setattr(factory.factory_sessions, "failing_tasks", lambda *a: [])
    monkeypatch.setattr(factory, "spend", lambda: None)
    monkeypatch.setattr(factory, "STATE", {"sessions": [], "hosts": [{"name": "last good"}]})
    monkeypatch.setattr(factory, "LAST_BY_PR", [{}])
    monkeypatch.setattr(factory, "LAST_GITHUB_ASKS", {})
    monkeypatch.setattr(factory.factory_asks, "store", lambda home: factory.factory_asks.GITHUB)
    monkeypatch.setattr(factory.factory_asks, "ask_py", lambda verb, repo_name, home: [ask()])
    data = factory.collect(None, None, {"at": NOW}, NOW)
    assert data["errors"] == {"omnigent": "omnigent is down"}
    assert data["hosts"] == [{"name": "last good"}]
    assert [a["id"] for a in data["asking"]] == ["a1"]
    assert [a["id"] for a in data["action_queue"]["asks"]] == ["a1"]


def test_a_card_ask_over_by_github_is_withdrawn_never_answered(
    factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = factory.factory_asks.adapter()
    calls = []

    class Server:
        def resolve(self, sid: str, eid: str, action: str, content=None) -> None:
            calls.append((sid, eid, action))

    card = {
        "session": "s1",
        "link": "l",
        "record": {**ask(id="question_1", done_check="github_secret:T"), "session": "s1"},
    }
    monkeypatch.setattr(adapter, "why_over", lambda a: "the secret T is set")
    left, closed = factory.factory_asks.card_asks([card], Server(), NOW, False)
    assert (len(left), closed, calls) == (1, set(), [])  # a plain collection writes nothing
    left, closed = factory.factory_asks.card_asks([card], Server(), NOW, True)
    assert (left, closed) == ([], {"question_1"})
    assert calls == [("s1", "question_1", "cancel")]


def test_done_checks_back_off_from_one_to_five_minutes_and_reset_on_a_change(factory) -> None:
    backoff, waits = factory.factory_asks.Backoff(), []
    now = 0.0
    for _ in range(5):
        assert backoff.due("k", ("a",), now)
        backoff.ran("k", ("a",), now, False)
        waits.append(backoff.held["k"][1])
        now += waits[-1]
    assert waits == [60, 120, 240, 300, 300]
    assert not backoff.due("k", ("a",), now - 1)
    assert backoff.due("k", ("a", "b"), now - 1)


def test_owner_backlog_lists_held_issues_and_only_an_orphaned_prs_own_hold(factory) -> None:
    found = queue(
        factory,
        [],
        [
            repo(
                issues=[issue(1, "loop:hold"), issue(2), issue(3, "needs-owner")],
                prs=[
                    pr(10),  # a stop order on a live PR
                    pr(11, closes=(1,), claim="orphaned"),  # its issue holds it
                    pr(12, claim="orphaned"),
                    pr(13, hold=False, claim="orphaned"),
                ],
            )
        ],
    )
    assert [(b["kind"], b["number"]) for b in found["backlog"]] == [("issue", 1), ("pr", 12)]
    assert found["asks"] == []


def test_held_issues_past_the_newest_page_are_still_fetched_and_shaped(factory) -> None:
    node = {
        "number": 5,
        "title": "old parked",
        "url": "u",
        "updatedAt": "2023-01-01T00:00:00Z",
        "labels": {"nodes": [{"name": "loop:hold"}]},
        "parent": None,
        "subIssuesSummary": {"total": 0, "completed": 0},
        "closedByPullRequestsReferences": {"nodes": []},
    }
    empty = {"nodes": []}
    raw = {"issues": empty, "open": empty, "merged": empty, "done": empty, "refs": empty}
    shaped = factory.shape_repo("o/a", {**raw, "held": {"nodes": [node]}}, {}, NOW)
    assert [b["number"] for b in factory.owner_backlog([shaped])] == [5]


def test_the_page_adds_no_label(factory) -> None:
    for name in ("factory.py", "factory_asks.py"):
        text = (SCRIPTS / name).read_text()
        assert "labels[]" not in text and "add-label" not in text
