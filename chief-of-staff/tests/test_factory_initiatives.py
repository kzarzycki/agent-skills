"""Active Initiatives (#5287): every PR and session in one row, states from real progress, sortable lists."""

from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
NOW = 1_700_000_000.0
DAY = 86400


def ago(days: float) -> str:
    return dt.datetime.fromtimestamp(NOW - days * DAY, dt.UTC).isoformat()


@pytest.fixture
def factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    sys.path.insert(0, str(SCRIPTS))
    import cos_values
    import factory as module

    monkeypatch.delenv("RUNNER_SERVER_URL", raising=False)
    (tmp_path / "cos.yml").write_text(
        "server: https://a.invalid\ndashboard:\n  repos: {o/a: a, o/b: b}\n"
    )
    module.configure(cos_values.load(home=tmp_path))
    return module


def issue(n: int, **k: object) -> dict:
    return {
        "number": n,
        "title": f"issue {n}",
        "url": f"https://github.com/o/a/issues/{n}",
        "labels": [],
        "epic": False,
        "parent": None,
        "stage": "Idea",
        "progress": [0, 0],
        "prs": [],
        "children": [],
        "stories": [],
        "landed": [],
        "sessions": [],
        "created": ago(30),
        "updated": ago(0),  # GitHub's own clock is always fresh here: no state may read it
        **k,
    }


def epic(n: int, done: int = 0, total: int = 0, **k: object) -> dict:
    return issue(n, epic=True, progress=[done, total], **k)


def story(n: int, closed: float | None = None) -> dict:
    return {"repo": "o/a", "number": n, "closed_at": None if closed is None else ago(closed)}


def pr(n: int, **k: object) -> dict:
    return {
        "number": n,
        "title": f"pr {n}",
        "url": f"https://github.com/o/a/pull/{n}",
        "stage": "Building",
        "ci": "pass",
        "draft": True,
        "hold": False,
        "issues": [],
        "sessions": [],
        "dependency": False,
        "created": ago(20),
        "updated": ago(0),
        **k,
    }


def sess(sid: str, role: str, status: str = "idle", *items: int, **k: object) -> dict:
    return {
        "id": sid,
        "title": f"session {sid}",
        "link": f"https://a.invalid/c/{sid}",
        "role": role,
        "status": status,
        "parent": None,
        "items": [f"o/a#{n}" for n in items],
        "repo": "a",
        "created": NOW - 3 * DAY,
        "updated": NOW,
        **k,
    }


def repo(**k: object) -> dict:
    return {"repo": "a", "full": "o/a", "prs": [], "issues": [], **k}


def ask(**k: object) -> dict:
    return {"id": "q", "ref": "", "session": None, "urgency": "normal", "created_at": NOW, **k}


def work(factory, repos=(), sessions=(), asks=(), manifest=()) -> dict:
    return factory.partition_work(list(manifest), list(repos), list(sessions), list(asks), NOW)[0]


def rows(w: dict) -> list[dict]:
    return [*w["main"], *w["parked"], *(r for g in w["other_work"] for r in g["rows"])]


def group(w: dict, key: str) -> dict:
    return next(g for g in w["other_work"] if g["key"] == key)


def ready(w: dict) -> list[int]:
    """What the Ready to build tab counts, in its order."""
    return [i["number"] for g in w["ready"] for i in g["items"]]


def only(w: dict) -> dict:
    [row] = rows(w)
    return row


def everything() -> tuple[list[dict], list[dict]]:
    """Every kind of item once: (repos, sessions)."""
    issues = [
        epic(1, 1, 2, children=[2], stories=[story(2), story(3, closed=1)]),
        issue(2, parent=1, prs=[50]),
        epic(4, 2, 2, stories=[story(5, closed=40), story(6, closed=30)]),
        epic(7),  # unstarted
        issue(8, prs=[51]),  # standalone, in flight
        issue(9, prs=[52], labels=["loop:hold"]),
        issue(10, stage="Spec approved"),
    ]
    prs = [
        pr(50, issues=[2]),
        pr(51, issues=[8]),
        pr(52, issues=[9]),
        pr(53),  # orphan
        pr(54, dependency=True, ci="pass"),
        pr(55, dependency=True, ci="fail"),
    ]
    sessions = [
        sess("epic-lead", "lead", "idle", 1),
        sess("epic-worker", "worker", "running", parent="epic-lead"),
        sess("solo-lead", "lead"),
        sess("brainstorm", "brainstorm"),
        sess("direct", "direct"),
        sess("idle-chat", "direct", updated=NOW - 9 * DAY),
        sess("held-worker", "worker", "idle", 9),
        sess("idle-worker", "worker"),
        sess("idle-verifier", "verifier"),
        sess("busy-worker", "worker", "running"),
        sess("alert", "other", scheduled=True, mine=False),
        sess("one-off", "other", mine=False),
        sess("mystery", "never-heard-of-it", mine=True),
        sess("pm", "manager", "running"),
    ]
    return [repo(prs=prs, issues=issues)], sessions


# ---- nothing dropped, nothing twice --------------------------------------------------------------------------


def test_every_pr_and_session_is_in_exactly_one_row(factory) -> None:
    repos, sessions = everything()
    w = work(factory, repos, sessions)
    shown = rows(w)
    assert Counter(p["number"] for r in shown for p in r["prs"]) == Counter(range(50, 56))
    assert Counter(s["id"] for r in shown for s in r["sessions"]) == Counter(
        s["id"] for s in sessions if s["role"] != "manager"
    )
    assert max(Counter(i["number"] for r in shown for i in r["issues"]).values()) == 1
    assert {r["id"] for r in w["main"]} == {
        "epic-a-1",
        "epic-a-4",
        "issue-a-8",
        "sess-solo-lead",
        "sess-brainstorm",
        "sess-direct",
    }
    assert [r["id"] for r in w["parked"]] == ["issue-a-9"]
    where = {g["key"]: {r["id"] for r in g["rows"]} for g in w["other_work"]}
    assert where == {
        "prs": {"pr-a-53"},
        "dependencies": {"pr-a-54", "pr-a-55"},
        "chats": {"sess-idle-chat"},
        "helpers": {"sess-idle-worker", "sess-idle-verifie"},
        "other": {"sess-busy-worker", "sess-alert", "sess-one-off", "sess-mystery"},
    }
    assert group(w, "dependencies")["failing_ci"] == 1
    assert [e["number"] for e in w["unstarted_epics"]] == [7]  # at stage Idea too
    assert ready(w) == [10]


def test_an_epics_children_show_inside_it_only(factory) -> None:
    repos, sessions = everything()
    row = next(r for r in work(factory, repos, sessions)["main"] if r["id"] == "epic-a-1")
    assert [i["number"] for i in row["issues"]] == [1, 2]
    assert [p["number"] for p in row["prs"]] == [50]
    assert {s["id"] for s in row["sessions"]} == {"epic-lead", "epic-worker"}


def test_a_pr_two_epics_share_shows_once_and_counts_for_both(factory) -> None:
    issues = [epic(1, 1, 1, stories=[story(3, 1)]), epic(2, 1, 1, stories=[story(4, 1)])]
    w = work(factory, [repo(issues=issues, prs=[pr(50, issues=[3, 4])])])
    assert sorted(len(r["prs"]) for r in w["main"]) == [0, 1]
    assert {r["state"] for r in w["main"]} == {"moving"}  # neither is all done while the PR is open


def test_a_story_in_another_repo_nests_under_its_epic(factory) -> None:
    far = {**story(5), "repo": "o/b"}
    other = {**repo(issues=[epic(5, 0, 1)]), "repo": "b", "full": "o/b"}
    w = work(factory, [other, repo(issues=[epic(1, 0, 1, stories=[far])])])
    assert only(w)["id"] == "epic-a-1" and only(w)["repos"] == ["a", "b"]


def test_a_pr_on_a_story_past_the_issue_cap_still_joins_its_epic(factory) -> None:
    w = work(factory, [repo(issues=[epic(1, 0, 1, stories=[story(3)])], prs=[pr(50, issues=[3])])])
    assert [p["number"] for p in only(w)["prs"]] == [50]


def test_a_pr_with_no_issue_goes_where_the_session_on_it_is(factory) -> None:
    repos = [repo(issues=[epic(1, 0, 1)], prs=[pr(50), pr(51, dependency=True)])]
    w = work(factory, repos, [sess("s", "lead", "idle", 1, 50, 51)])
    assert [p["number"] for p in w["main"][0]["prs"]] == [50]
    assert [r["id"] for r in group(w, "dependencies")["rows"]] == ["pr-a-51"]


def test_sessions_that_start_each_other_are_still_shown_once(factory) -> None:
    loop = [sess("a", "direct", parent="b"), sess("b", "direct", parent="a")]
    helpers = [sess("c", "worker", parent="d"), sess("d", "worker", parent="c")]
    w = work(factory, sessions=[*loop, *helpers])
    shown = rows(w)
    assert len(w["main"]) == 1  # one row for the two
    assert Counter(s["id"] for r in shown for s in r["sessions"]) == Counter("abcd")


@pytest.mark.parametrize(
    "s, flight",
    [
        (sess("s", "worker", "idle", 8), True),
        (sess("s", "mystery", "running", 8), True),
        (sess("s", "mystery", "idle", 8), False),
        (sess("s", "other", "running", 8, scheduled=True), False),
    ],
    ids=["idle-worker", "unknown-running", "unknown-idle", "alert"],
)
def test_an_issue_is_in_flight_once_someone_works_on_it(factory, s: dict, flight: bool) -> None:
    w = work(factory, [repo(issues=[issue(8, stage="Spec approved")])], [s])
    assert [r["id"] for r in w["main"]] == (["issue-a-8"] if flight else [])
    assert ready(w) == ([] if flight else [8])


@pytest.mark.parametrize(
    "k, group_key",
    [
        ({"role": "other", "mine": True}, None),
        ({"role": "other", "keep": True}, None),
        ({"role": "worker", "keep": True}, "helpers"),
        ({"role": "lead", "scheduled": True}, "other"),
    ],
    ids=["opened-by-the-owner", "kept", "kept-worker", "scheduled"],
)
def test_where_a_lone_session_goes(factory, k: dict, group_key: str | None) -> None:
    w = work(factory, sessions=[{**sess("s", ""), **k}])
    found = next((g["key"] for g in w["other_work"] if g["rows"]), None)
    assert found == group_key and bool(w["main"]) is (group_key is None)


def test_held_issues_nobody_works_on_stay_in_the_owner_backlog(factory) -> None:
    held = {"labels": ["loop:hold"]}
    repos = [repo(issues=[epic(1, **held), issue(2, stage="Spec approved", **held)])]
    w = work(factory, repos)
    assert w["ready"] == [] and w["unstarted_epics"] == [] and rows(w) == []
    assert len(factory.owner_backlog(repos)) == 2


def test_a_manifest_entry_with_no_work_is_unstarted_and_leaves_its_epic_so(
    factory,
) -> None:
    entries = [
        {"id": "idea", "title": "Idea", "paused": "later"},
        {"id": "x", "title": "X", "epics": ["o/a#1"]},
    ]
    w = work(factory, [repo(issues=[epic(1)])], manifest=entries)
    assert [e["id"] for e in w["unstarted"]] == ["idea", "x"] and rows(w) == []
    assert [e["number"] for e in w["unstarted_epics"]] == [1]


# ---- states ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "days, state", [(13.9, "moving"), (14.1, "stalled")], ids=["inside", "past"]
)
def test_an_epic_moves_for_14_days_after_a_story_closes(factory, days: float, state: str) -> None:
    row = only(work(factory, [repo(issues=[epic(1, 1, 2, stories=[story(3, days)])])]))
    assert row["state"] == state  # whatever `updated` says
    assert row["last_progress_at"] == pytest.approx(NOW - days * DAY, abs=1)


@pytest.mark.parametrize("days, state", [(4.9, "moving"), (5.1, "stalled")])
@pytest.mark.parametrize("known_by", ["issue", "repo"])
def test_standalone_work_moves_for_5_days_after_a_pr_merges(
    factory, days: float, state: str, known_by: str
) -> None:
    merged = {"number": 40, "at": ago(days)}
    i = issue(8, prs=[50], landed=[merged] if known_by == "issue" else [])
    r = repo(issues=[i], prs=[pr(50)])
    if known_by == "repo":
        r["landed"] = [{**merged, "issues": [8]}]
    assert only(work(factory, [r]))["state"] == state


def test_a_merged_pr_a_manifest_entry_lists_is_its_progress(factory) -> None:
    merged = {"number": 40, "at": ago(13), "issues": []}
    entry = {"id": "x", "title": "X", "issues": ["o/a#8"], "prs": ["o/a#40"]}
    row = only(work(factory, [repo(issues=[issue(8)], landed=[merged])], manifest=[entry]))
    assert row["state"] == "moving"
    assert (row["stories"], row["finished"]) == ([1, 2], False)


def test_a_story_a_manifest_entry_lists_beside_its_epic_counts_once(factory) -> None:
    e = epic(1, 1, 2, children=[2], stories=[story(2), story(3, 1)])
    entry = {"id": "x", "title": "X", "epics": ["o/a#1"], "issues": ["o/a#2"]}
    w = work(factory, [repo(issues=[e, issue(2, parent=1)])], manifest=[entry])
    assert only(w)["stories"] == [1, 2]


def test_the_windows_are_settings(factory, tmp_path: Path) -> None:
    import cos_values

    (tmp_path / "cos.yml").write_text(
        "server: https://a.invalid\ndashboard:\n  repos: {o/a: a}\n"
        "  epic_moving_days: 2\n  standalone_moving_days: 9\n"
    )
    factory.configure(cos_values.load(home=tmp_path))
    issues = [
        epic(1, 1, 2, stories=[story(3, 3)]),
        issue(8, prs=[50], landed=[{"number": 4, "at": ago(8)}]),
    ]
    w = work(factory, [repo(issues=issues, prs=[pr(50)])])
    assert {r["id"]: r["state"] for r in w["main"]} == {
        "epic-a-1": "stalled",
        "issue-a-8": "moving",
    }


def test_nothing_done_yet_is_no_progress_yet(factory) -> None:
    row = only(work(factory, [repo(issues=[issue(8, prs=[50])], prs=[pr(50)])]))
    assert (row["state"], row["last_progress_at"]) == ("stalled", None)


def test_a_running_session_is_progress_now(factory) -> None:
    row = only(work(factory, [repo(issues=[epic(1, 0, 1)])], [sess("s", "worker", "running", 1)]))
    assert (row["state"], row["last_progress_at"]) == ("moving", NOW)


def test_an_epic_whose_stories_are_all_closed_asks_for_a_check(factory) -> None:
    done = epic(1, 2, 2, stories=[story(3, 1), story(4, 1)])
    row = only(work(factory, [repo(issues=[done])]))
    assert row["state"] == "all_stories_done"
    assert row["prompt"] == "Check for remaining work, then close or add a story."
    row = only(work(factory, [repo(issues=[{**done, "prs": [50]}], prs=[pr(50)])]))
    assert row["state"] == "moving" and not row["prompt"]


HELD = {"labels": ["loop:hold"]}


@pytest.mark.parametrize(
    "k, asks, state",
    [
        ({}, [ask(ref="o/a#1")], "needs_you"),
        ({}, [ask(ref="o/a#3")], "needs_you"),  # on a story
        ({}, [ask(session="s")], "needs_you"),
        ({}, [ask(ref="o/a#99")], "moving"),
        (HELD, [ask(ref="o/a#1")], "needs_you"),
        (HELD, [], "parked"),
        ({"needs_owner": True}, [], "moving"),  # a label is no ask
    ],
)
def test_only_an_open_ask_needs_you_and_it_outranks_a_hold(
    factory, k: dict, asks: list, state: str
) -> None:
    e = epic(1, 1, 2, stories=[story(3), story(4, 1)], **k)
    w = work(factory, [repo(issues=[e])], [sess("s", "lead", "running", 1)], asks)
    assert only(w)["state"] == state
    assert len(w["parked"]) == (state == "parked")


def test_collect_wires_the_open_asks_into_the_state(
    factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = {"id": "g", "kind": "decision", "blocked_ref": "o/a#8", "question": "Which?"}
    shaped = repo(issues=[issue(8, prs=[50])], prs=[pr(50)], merged=[])
    monkeypatch.setattr(factory, "shape_repo", lambda *a: shaped)
    monkeypatch.setattr(factory, "collect_omnigent", lambda *a: ([], [], {}, []))
    monkeypatch.setattr(factory, "limits", lambda *a: {})
    monkeypatch.setattr(factory, "spend", lambda: {"prs": {"o/a#50": 1.5, "o/b#50": 9}})
    monkeypatch.setattr(factory.factory_asks, "store", lambda home: factory.factory_asks.GITHUB)
    monkeypatch.setattr(factory.factory_asks, "github_asks", lambda *a: [raw])
    data = factory.collect(None, None, {"at": NOW, "o/a": {}}, NOW)
    [row] = data["work"]["main"]
    assert (row["state"], row["asks"], row["cost"]) == ("needs_you", 1, 1.5)
    assert data["action_queue"]["asks"][0]["initiative_id"] == "issue-a-8"
    json.dumps(data)


# ---- what GitHub's answer becomes ----------------------------------------------------------------------------


def raw_issue(n: int, **k: object) -> dict:
    return {
        "number": n,
        "title": "t",
        "url": "u",
        "createdAt": ago(9),
        "updatedAt": ago(0),
        "labels": {"nodes": []},
        "parent": None,
        "subIssuesSummary": {"total": 0, "completed": 0},
        "closedByPullRequestsReferences": {"nodes": []},
        **k,
    }


def raw_pr(n: int, **k: object) -> dict:
    return {
        "number": n,
        "title": "t",
        "url": "u",
        "isDraft": False,
        "createdAt": ago(9),
        "updatedAt": ago(0),
        "labels": {"nodes": []},
        "closingIssuesReferences": {"nodes": []},
        **k,
    }


def raw_repo(issues: list, prs: list, merged: list = (), done: list = ()) -> dict:
    return {
        "issues": {"nodes": issues},
        "open": {"nodes": prs},
        "merged": {"nodes": list(merged)},
        "done": {"nodes": list(done)},
        "refs": {"nodes": []},
    }


@pytest.mark.parametrize(
    "k, dependency",
    [
        ({"author": {"login": "renovate"}}, True),
        ({"author": {"login": "dependabot[bot]"}}, True),
        ({"headRefName": "renovate/vite-8.x"}, True),
        ({"headRefName": "dependabot/npm/x"}, True),
        ({"labels": {"nodes": [{"name": "dependencies"}]}}, True),
        ({"author": {"login": "someone"}, "headRefName": "fix/renovate"}, False),
        ({"author": None}, False),
    ],
)
def test_a_dependency_pr_is_told_by_author_branch_or_label(
    factory, k: dict, dependency: bool
) -> None:
    shaped = factory.shape_repo("o/a", raw_repo([], [raw_pr(5, **k)]), {}, NOW)
    key = "dependencies" if dependency else "prs"
    assert [r["id"] for r in group(work(factory, [shaped]), key)["rows"]] == ["pr-a-5"]


def test_the_shaped_records_carry_real_progress(factory) -> None:
    far = {"number": 7, "closedAt": None, "repository": {"nameWithOwner": "o/b"}}
    e = raw_issue(
        1,
        labels={"nodes": [{"name": "epic"}]},
        subIssuesSummary={"total": 2, "completed": 1},
        subIssues={"nodes": [{"number": 3, "closedAt": ago(6)}, far]},
        landed={"nodes": [{"number": 40, "mergedAt": ago(3)}, {"number": 41, "mergedAt": None}]},
    )
    stray = raw_issue(9, parent={"number": 1, "repository": {"nameWithOwner": "o/b"}})
    shaped = factory.shape_repo("o/a", raw_repo([e, stray], []), {}, NOW)
    assert shaped["issues"][0]["children"] == []  # o/b#1 is not o/a#1
    [row] = work(factory, [shaped])["main"]
    assert row["last_progress_at"] == pytest.approx(NOW - 3 * DAY, abs=1)
    assert row["progress_ratio"] == 0.5 and row["created_at"] == pytest.approx(NOW - 9 * DAY, abs=1)


@pytest.mark.parametrize(
    "issues, prs, caps",
    [
        (99, 59, []),
        (100, 59, [{"repo": "a", "issues": True, "prs": False}]),
        (99, 60, [{"repo": "a", "issues": False, "prs": True}]),
    ],
)
def test_a_repo_that_reaches_the_cap_is_named(factory, issues: int, prs: int, caps: list) -> None:
    raw = raw_repo([raw_issue(n) for n in range(issues)], [raw_pr(1000 + n) for n in range(prs)])
    w = work(factory, [factory.shape_repo("o/a", raw, {}, NOW)])
    assert w["caps"] == caps
    assert "issues(states:OPEN, first:100," in factory.GQL
    assert "pullRequests(states:OPEN, first:60," in factory.GQL
    html = render(w)
    said = "Showing newest 100 open issues / 60 open PRs per repo (capped in: a "
    assert (said in html) is bool(caps)


# ---- order -----------------------------------------------------------------------------------------------------


def test_the_default_order_is_the_states_then_what_is_most_pressing(factory) -> None:
    def closed(n: int, days: float) -> dict:
        return epic(n, 1, 2, stories=[story(n + 100, days)])

    issues = [
        closed(1, 40),
        closed(2, 60),
        epic(3, 1, 1, stories=[story(103, 1)]),
        closed(4, 3),
        closed(5, 1),
        closed(6, 9),
        closed(7, 9),
        closed(8, 9),
        closed(9, 9),
        epic(10, 0, 2),
    ]
    asks = [
        ask(ref="o/a#7", created_at=NOW - 50),
        ask(ref="o/a#8", created_at=NOW - 90),
        ask(ref="o/a#9", created_at=NOW, urgency="urgent"),
    ]
    w = work(factory, [repo(issues=issues)], [sess("s", "worker", "running", 6)], asks)
    order = [int(r["id"].rsplit("-", 1)[1]) for r in w["main"]]
    assert order == [9, 8, 7, 6, 5, 4, 3, 2, 1, 10]
    assert [r["order"] for r in w["main"]] == list(range(10))


def test_an_ask_with_no_time_sorts_after_the_timed_ones(factory) -> None:
    prs = [pr(50, issues=[7]), pr(51, issues=[8]), pr(52, issues=[9])]
    asks = [ask(ref="o/a#7", created_at=None), ask(ref="o/a#8"), ask(ref="o/a#9", created_at=None)]
    asks.append(ask(ref="o/a#9", created_at=NOW - 9))  # one of its two has a time
    w = work(factory, [repo(issues=[issue(7), issue(8), issue(9)], prs=prs)], asks=asks)
    assert [r["id"] for r in w["main"]] == ["issue-a-9", "issue-a-8", "issue-a-7"]


# ---- the page ----------------------------------------------------------------------------------------------------

HARNESS = r"""
const store = STORE, on = {}, els = {};
const el = () => ({innerHTML: "", className: "", textContent: "", classList: {toggle() {}}});
globalThis.document = {activeElement: null, getElementById: () => null, querySelector: s => (els[s] = els[s] || el()),
  addEventListener(t, f) { (on[t] = on[t] || []).push(f); }};
globalThis.localStorage = {getItem: k => store[k] ?? null, setItem(k, v) { store[k] = v; }};
globalThis.scrollY = 0; globalThis.scrollTo = () => {}; globalThis.setInterval = () => {};
globalThis.fetch = () => new Promise(() => {});
const press = (scope, sort) => on.click.forEach(f => f({target: {classList: {contains: () => false},
  closest: s => s === "[data-sort]" ? {dataset: {scope, sort}} : null}}));
const page = () => document.querySelector("#app").innerHTML;
"""


def run_page(w: dict, then: str, store: dict | None = None) -> dict:
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    page = (SCRIPTS / "factory.html").read_text()
    js = re.search(r"<script>(.*)</script>", page, re.DOTALL).group(1)
    data = {"asof": 1, "stages": ["Idea", "Spec approved", "Building"], "work": w}
    test = f"D = {json.dumps(data)}; STAGES = D.stages; render(); {then}"
    out = "; process.stdout.write(JSON.stringify({html: page(), store}));"
    done = subprocess.run(
        ["node", "-e", HARNESS.replace("STORE", json.dumps(store or {})) + js + test + out],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def render(w: dict, then: str = "", store: dict | None = None) -> str:
    return run_page(w, then, store)["html"]


def listed(html: str) -> list[str]:
    return re.findall(r'<details class="init [^>]*id="init-([^"]+)"', html)


def sortable(factory) -> dict:
    """Three rows that every key orders apart, `z` with no value for any key but `state`."""
    blank = dict.fromkeys(["progress_ratio", "last_progress_at", "created_at", "repo", "cost"])
    base = work(factory, [repo(issues=[epic(1, 0, 1)])])["main"][0]
    x = {"progress_ratio": 0.2, "last_progress_at": 200, "created_at": 100, "repo": "b", "cost": 10}
    y = {"progress_ratio": 0.9, "last_progress_at": 100, "created_at": 300, "repo": "a", "cost": 9}
    made = [{**base, "id": i, **v} for i, v in (("z", blank), ("x", x), ("y", y))]
    main = [{**r, "order": n} for n, r in enumerate(made)]
    groups = [{"key": "prs", "title": "PRs", "failing_ci": 0, "rows": main}]
    return {"main": main, "parked": [], "other_work": groups, "caps": []}


@pytest.mark.parametrize(
    "key, up, down",
    [
        ("state", "zxy", "yxz"),
        ("progress", "xyz", "yxz"),
        ("recency", "yxz", "xyz"),
        ("age", "xyz", "yxz"),
        ("repo", "yxz", "xyz"),
        ("cost", "yxz", "xyz"),
    ],
)
@pytest.mark.parametrize("scope", ["main", "prs"])
def test_each_key_sorts_both_ways_with_missing_values_last(
    factory, scope: str, key: str, up: str, down: str
) -> None:
    w = sortable(factory)
    part = slice(0, 3) if scope == "main" else slice(3, 6)
    start = {"factory.sort": json.dumps({scope: ["cost" if key != "cost" else "age", "asc"]})}
    press = f"press('{scope}', '{key}');"
    first, second = render(w, press, start), render(w, press * 2, start)
    assert ("".join(listed(first)[part]), "".join(listed(second)[part])) == (up, down)
    assert len(listed(first)) == 6  # sorting hides nothing
    button = re.search(rf'<button[^>]*id="sort-{scope}-{key}"[^>]*>[^<]*', second)[0]
    assert 'aria-pressed="true"' in button and "descending" in button and "↓" in button
    assert "↑" in re.search(rf'id="sort-{scope}-{key}"[^>]*>[^<]*', first)[0]


def test_the_sort_survives_a_refresh_and_a_reload(factory) -> None:
    w = sortable(factory)
    after = run_page(w, "press('main', 'age'); press('main', 'age'); rerender();")
    assert "".join(listed(after["html"])[:3]) == "yxz"
    assert "".join(listed(render(w, "", after["store"]))[:3]) == "yxz"
    assert "".join(listed(render(w, "", {"factory.sort": "{not json"}))[:3]) == "zxy"
    assert "".join(listed(render(w, "", {"factory.sort": '{"main":["gone","asc"]}'}))[:3]) == "zxy"


def test_other_work_opens_oldest_progress_first(factory) -> None:
    assert "".join(listed(render(sortable(factory)))[3:]) == "yxz"


def test_the_folded_headers_count_every_row(factory) -> None:
    repos, sessions = everything()
    w = work(factory, repos, sessions)
    html = render(w)
    assert len(listed(html)) == len(rows(w))
    head = html[html.index('id="other-work"') :].split("</summary>")[0]
    counts = [int(n) for n in re.findall(r"\((\d+)", re.sub(r"<[^>]+>", "", head))]
    assert counts == [10, 1, 2, 1, 2, 4] and "1 failing CI" in head
    assert '<details class="fold" id="other-work">' in html  # folded
    assert '<details class="fold" id="parked"><summary>Parked (1)' in html
    assert "Check for remaining work, then close or add a story." in html
    assert "no progress yet" in html and "progress: running now" in html
    pane = html[html.index('id="ready"') :].split('id="shipped"')[0]
    assert "#7 issue 7" in pane and "#10 issue 10" in pane and "Ready to build (1)" in html


def test_the_page_escapes_what_a_row_carries(factory) -> None:
    bad = "<img src=x>"
    entries = [{"id": "x", "title": bad}]
    e = epic(1, 0, 1, title=bad)
    assert "<img" not in render(work(factory, [repo(issues=[e])], manifest=entries))


def test_a_link_moves_no_ask_of_a_session_a_manifest_entry_lists(factory) -> None:
    entry = {"id": "x", "title": "X", "sessions": ["s"]}
    asks = [ask(session="s", links=["o/a#1"])]
    w = work(factory, [repo(issues=[epic(1, 0, 1)])], [sess("s", "lead")], asks, [entry])
    assert [r["id"] for r in w["main"] if r["state"] == "needs_you"] == ["x"]
