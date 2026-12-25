"""The Ready to build tab (#5297), and no Claim Gaps tab without a lost PR (#5296)."""

from __future__ import annotations

import re
from collections import Counter

import pytest
from test_factory_initiatives import (  # noqa: F401 (factory is a fixture)
    NOW,
    ago,
    epic,
    factory,
    group,
    issue,
    pr,
    raw_issue,
    raw_pr,
    raw_repo,
    ready,
    render,
    repo,
    rows,
    sess,
    story,
    work,
)


def approved(n: int, days: float | None = 1, **k: object) -> dict:
    return issue(n, stage="Spec approved", approved_at=None if days is None else ago(days), **k)


def in_rows(w: dict) -> list[int]:
    return [i["number"] for r in rows(w) for i in r["issues"]]


def pane(html: str, tab: str = "ready") -> str:
    return html[html.index(f'<div class="ops-pane off" id="{tab}">') :].split(
        '<div class="ops-pane'
    )[1]


def numbers(html: str) -> list[int]:
    return [int(n) for n in re.findall(r">#(\d+) issue", pane(html))]


# ---- each approved issue in one view ---------------------------------------------------------------------------


def test_each_open_story_of_an_epic_is_in_exactly_one_view(factory) -> None:  # noqa: F811
    """In flight and unapproved stories stay in the epic's row, the idle approved one is only in Ready to build."""
    stories = [story(2), story(3), story(4), story(5, closed=1)]
    issues = [
        epic(1, 1, 4, children=[2, 3, 4], stories=stories),
        issue(2, parent=1, stage="Building", prs=[50]),
        approved(3, parent=1),
        issue(4, parent=1),
    ]
    w = work(factory, [repo(issues=issues, prs=[pr(50, issues=[2])])])
    [row] = w["main"]
    assert Counter([*in_rows(w), *ready(w)]) == Counter([1, 2, 3, 4])
    assert (in_rows(w), ready(w)) == ([1, 2, 4], [3])
    assert (row["ready"], row["stories"]) == (1, [1, 4])  # the closed story counts as done
    [g] = w["ready"]
    assert (g["id"], g["title"]) == (row["id"], row["title"])
    html = render(w)
    assert 'href="#ready-epic-a-1" data-tab="ready">1 ready to build</a>' in html
    assert 'id="ready-epic-a-1"' in pane(html)
    # each story's title once on the page
    assert [html.count(f"issue {n}</a>") for n in (2, 3, 4)] == [1, 1, 1]


def test_every_approved_issue_is_in_exactly_one_view(factory) -> None:  # noqa: F811
    issues = [
        epic(1, 0, 4, children=[2, 3, 4, 5], stories=[story(n) for n in (2, 3, 4, 5)]),
        approved(2, parent=1),
        approved(3, parent=1),
        approved(4, parent=1, prs=[50]),
        approved(5, parent=1, labels=["loop:hold"]),
        approved(6),
        approved(7),
        approved(8, prs=[51]),
        {**approved(9), "epic": True},  # nobody has split it yet
        {**approved(10), "epic": True, "progress": [0, 1], "stories": [story(99)]},
    ]
    sessions = [sess("s3", "worker", "running", 3), sess("s7", "lead", "running", 7)]
    w = work(factory, [repo(issues=issues, prs=[pr(50, issues=[4]), pr(51, issues=[8])])], sessions)
    assert Counter([*in_rows(w), *ready(w)]) == Counter(range(1, 11))
    assert sorted(ready(w)) == [2, 6, 9]
    assert w["unstarted_epics"] == []


def test_a_story_in_another_repo_is_ready_under_its_epic(factory) -> None:  # noqa: F811
    far = {**repo(issues=[approved(5)]), "repo": "b", "full": "o/b"}
    e = epic(1, 0, 1, stories=[{**story(5), "repo": "o/b"}])
    w = work(factory, [far, repo(issues=[e])])
    [g] = w["ready"]
    assert (g["id"], g["items"][0]["repo"], w["main"][0]["ready"]) == ("epic-a-1", "b", 1)


def test_the_ready_work_of_a_parked_epic_says_so(factory) -> None:  # noqa: F811
    e = epic(1, 0, 1, children=[2], labels=["loop:hold"])
    w = work(factory, [repo(issues=[e, approved(2, parent=1)])])
    assert w["parked"][0]["ready"] == 1 and w["ready"][0]["parked"]
    assert "⏸ parked" in pane(render(w))


def test_a_manifest_entry_whose_work_is_all_ready_links_to_it(factory) -> None:  # noqa: F811
    entry = {"id": "x", "title": "X", "issues": ["o/a#8"]}
    w = work(factory, [repo(issues=[approved(8)])], manifest=[entry])
    assert (in_rows(w), w["ready"][0]["id"], w["main"][0]["finished"]) == ([], "x", False)
    assert "All its open work is ready to build." in render(w)


# ---- groups, bugs first, wait ----------------------------------------------------------------------------------


def grouped(factory) -> dict:  # noqa: F811
    bug = {"labels": ["kind:bug"]}
    issues = [
        epic(1, 0, 4, children=[11, 12, 13, 14]),
        approved(11, 9, parent=1),
        approved(12, 2, parent=1, **bug),
        approved(13, None, parent=1),
        approved(14, 4, parent=1, **bug),
        epic(2, 0, 2, children=[21, 22]),
        approved(21, 20, parent=2),
        approved(22, 5, parent=2),
        approved(31, 50),
        approved(32, 1, **bug),
    ]
    return work(factory, [repo(issues=issues)])


def test_groups_are_epics_then_standalone_with_bugs_first(factory) -> None:  # noqa: F811
    w = grouped(factory)
    assert [(g["id"], [i["number"] for i in g["items"]]) for g in w["ready"]] == [
        ("epic-a-1", [14, 12, 11, 13]),
        ("epic-a-2", [21, 22]),
        (None, [32, 31]),
    ]


def test_the_wait_sorts_both_ways_with_bugs_first_and_standalone_last(factory) -> None:  # noqa: F811
    w = grouped(factory)
    longest, shortest = render(w), render(w, "press('ready', 'wait');")
    assert numbers(longest) == [21, 22, 14, 12, 11, 13, 32, 31]
    assert numbers(shortest) == [12, 14, 11, 13, 22, 21, 32, 31]
    button = '<button[^>]*id="sort-ready-wait"[^>]*>[^<]*'
    assert "descending" in re.search(button, longest)[0]
    assert "ascending" in re.search(button, shortest)[0]
    assert pane(longest).count("approval time unknown") == 1
    assert "Ready to build (8)" in longest
    assert numbers(render(w, "press('ready', 'wait'); press('ready', 'wait');")) == numbers(longest)
    assert numbers(render(w, "", {"factory.sort": '{"ready":["wait","asc"]}'})) == numbers(shortest)


def labels(*names: str) -> dict:
    return {"nodes": [{"name": n} for n in names]}


def added(*events: tuple) -> dict:
    return {
        "nodes": [{"createdAt": ago(d), "label": {"name": n} if n else None} for n, d in events]
    }


@pytest.mark.parametrize(
    "on, events, days",
    [
        (["approved:spec"], [("approved:spec", 6), ("size:S", 1)], 6),
        (["approved:spec"], [("approved:spec", 6), ("approved:spec", 2)], 2),  # approved again
        (["approved:spec", "approved:plan"], [("approved:spec", 6), ("approved:plan", 1)], 6),
        (["spec:paths"], [("approved:spec", 6), ("spec:paths", 3), (None, 1)], 3),
        (["approved:spec"], [], None),
    ],
    ids=["once", "again", "plan-later", "scoped", "unknown"],
)
def test_the_wait_starts_at_the_approval_not_the_last_update(
    factory,  # noqa: F811
    on: list,
    events: list,
    days: float | None,
) -> None:
    raw = raw_issue(8, labels=labels(*on), approvals=added(*events))  # updated just now
    w = work(factory, [factory.shape_repo("o/a", raw_repo([raw], []), {}, NOW)])
    [item] = w["ready"][0]["items"]
    want = None if days is None else pytest.approx(NOW - days * 86400, abs=1)
    assert item["approved_at"] == want
    assert "itemTypes:[LABELED_EVENT]" in factory.GQL


# ---- no Claim Gaps -----------------------------------------------------------------------------------------------


def test_untouched_prs_the_claim_gaps_tab_listed_are_all_still_shown(factory) -> None:  # noqa: F811
    """Non-bot PRs nobody touched for over two days: with an epic, with an issue alone, with neither."""
    old = {"updatedAt": ago(6), "createdAt": ago(20)}
    closes = lambda n: {"closingIssuesReferences": {"nodes": [{"number": n}]}}
    linked = lambda n: {"closedByPullRequestsReferences": {"nodes": [{"number": n}]}}
    raw = raw_repo(
        [
            raw_issue(1, labels=labels("epic"), subIssuesSummary={"total": 1, "completed": 0}),
            raw_issue(2, parent={"number": 1}, **linked(50)),
            raw_issue(3, **linked(51)),
        ],
        [raw_pr(50, **old, **closes(2)), raw_pr(51, **old, **closes(3)), raw_pr(52, **old)],
    )
    shaped = factory.shape_repo("o/a", raw, {}, NOW)
    assert {p["claim"] for p in shaped["prs"]} == {"unclaimed"}  # each was a claim gap
    w = work(factory, [shaped])
    assert sorted((r["state"], [p["number"] for p in r["prs"]]) for r in w["main"]) == [
        ("stalled", [50]),
        ("stalled", [51]),
    ]
    assert [p["number"] for r in group(w, "prs")["rows"] for p in r["prs"]] == [52]
    html = render(w)
    assert all(f"a#{n} t<" in html for n in (50, 51, 52))


def test_the_page_has_no_claim_gaps_tab(factory) -> None:  # noqa: F811
    html = render(work(factory, [repo(prs=[pr(50, claim="unclaimed")])]))
    assert "claim gaps" not in html.lower() and 'id="gaps"' not in html and "Backlog (" not in html
