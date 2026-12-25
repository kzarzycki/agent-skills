"""#5337: an unused chat of the owner's folds into Other work, and returns to the main list when it is used."""

from __future__ import annotations

import re
from collections import Counter

import pytest
from test_factory_initiatives import (  # noqa: F401 (factory is a fixture)
    DAY,
    NOW,
    ask,
    factory,
    group,
    issue,
    listed,
    pr,
    render,
    repo,
    rows,
    sess,
    work,
)

OLD = NOW - 9 * DAY


def chat(sid: str = "chat", role: str = "direct", **k: object) -> dict:
    return sess(sid, role, **{"updated": OLD, "created": OLD - DAY, **k})


def folded(w: dict) -> list[str]:
    return [r["id"].removeprefix("sess-") for r in group(w, "chats")["rows"]]


def in_main(w: dict) -> list[str]:
    return [r["id"].removeprefix("sess-") for r in w["main"]]


@pytest.mark.parametrize("role", ["direct", "brainstorm", "other"])
@pytest.mark.parametrize("days, idle", [(4.9, False), (5, True), (5.1, True)])
def test_an_unused_chat_folds_after_the_standalone_window(
    factory,  # noqa: F811
    role: str,
    days: float,
    idle: bool,
) -> None:
    w = work(factory, sessions=[chat(role=role, mine=True, updated=NOW - days * DAY)])
    assert (folded(w), in_main(w)) == ((["chat"], []) if idle else ([], ["chat"]))


def test_the_window_is_the_standalone_setting(factory, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(factory, "STANDALONE_DAYS", 10)
    assert in_main(work(factory, sessions=[chat()])) == ["chat"]


@pytest.mark.parametrize(
    "k, below",
    [
        ({"updated": NOW}, []),
        ({"status": "running"}, []),
        ({"cards": 1}, []),
        ({"updated": None, "created": None}, []),
        ({}, [sess("w", "worker", parent="chat")]),
        ({}, [sess("w", "worker", "running", parent="chat", updated=OLD)]),
        ({}, [sess("w", "worker", parent="chat", updated=OLD, cards=1)]),
        ({}, [chat("mid", parent="chat"), sess("w", "worker", parent="mid")]),
        ({}, [sess("w", "lead", "idle", 8, parent="chat")]),
        ({}, [sess("w", "other", parent="chat", scheduled=True)]),
        ({}, [sess("pm", "manager", parent="chat")]),
    ],
    ids=[
        "used-again",
        "running",
        "card",
        "unknown-time",
        "child-used",
        "child-running",
        "child-card",
        "grandchild-used",
        "child-in-another-row",
        "child-alert",
        "child-coordinator",
    ],
)
def test_a_chat_in_use_stays_in_the_main_list(factory, k: dict, below: list) -> None:  # noqa: F811
    w = work(factory, [repo(issues=[issue(8)])], [chat(**k), *below])
    assert folded(w) == [] and "chat" in in_main(w)


@pytest.mark.parametrize("asker", ["chat", "w"])
@pytest.mark.parametrize("ref", ["", "o/a#8"], ids=["on-the-chat", "on-an-issue"])
def test_an_open_ask_keeps_a_chat_in_the_main_list(
    factory,  # noqa: F811
    asker: str,
    ref: str,
) -> None:
    """Even when the ask itself marks another row."""
    repos = [repo(issues=[issue(8, prs=[50])], prs=[pr(50)])]
    sessions = [chat(), sess("w", "worker", parent="chat", updated=OLD)]
    w = work(factory, repos, sessions, [ask(session=asker, ref=ref)])
    assert folded(w) == [] and "chat" in in_main(w)
    needs = {r["id"] for r in w["main"] if r["state"] == "needs_you"}
    assert needs == ({"issue-a-8"} if ref else {"sess-chat"})


def test_leads_and_issues_never_fold(factory) -> None:  # noqa: F811
    sessions = [chat("lead", "lead"), chat("on-it", "direct", items=["o/a#8"])]
    w = work(factory, [repo(issues=[issue(8)])], sessions)
    assert folded(w) == [] and sorted(in_main(w)) == ["issue-a-8", "lead"]


def test_a_folded_chat_keeps_what_is_under_it_and_nothing_shows_twice(factory) -> None:  # noqa: F811
    sessions = [
        chat(),
        sess("w", "worker", parent="chat", updated=OLD),
        chat("below", parent="chat"),
        chat("busy", updated=NOW),
        chat("loop-a", parent="loop-b"),
        chat("loop-b", parent="loop-a"),
    ]
    w = work(factory, [repo(prs=[pr(50)])], sessions)
    assert Counter(s["id"] for r in rows(w) for s in r["sessions"]) == Counter(
        s["id"] for s in sessions
    )
    assert in_main(w) == ["busy"]
    [mine] = [r for r in group(w, "chats")["rows"] if r["id"] == "sess-chat"]
    assert {s["id"] for s in mine["sessions"]} == {"chat", "w", "below"}


def test_the_group_lists_links_oldest_use_first(factory) -> None:  # noqa: F811
    merged = {"number": 40, "at": "2023-11-14T00:00:00Z", "issues": []}
    sessions = [
        chat("a", updated=NOW - 7 * DAY, created=NOW - 50 * DAY),
        chat("b", updated=NOW - 20 * DAY, created=NOW - 21 * DAY),
        # its worker's use counts, and so does no PR that merged
        chat("c", updated=NOW - 30 * DAY, items=["o/a#40"]),
        sess("w", "worker", parent="c", updated=NOW - 6 * DAY),
    ]
    w = work(factory, [repo(landed=[merged])], sessions)
    assert folded(w) == ["b", "a", "c"]
    assert [r["order"] for r in group(w, "chats")["rows"]] == [0, 1, 2]
    html = render(w)
    assert listed(html) == ["sess-b", "sess-a", "sess-c"]
    assert "Your idle chats (3)" in re.sub(r"<[^>]+>", "", html)
    assert 'href="https://a.invalid/c/b"' in html and html.count("last used") == 3
    assert "no progress yet" not in html
    turned = render(w, "press('chats', 'recency');")
    assert listed(turned) == ["sess-c", "sess-a", "sess-b"]
