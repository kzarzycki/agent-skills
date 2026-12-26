"""Work queued behind another open PR or a GitHub-blocked issue reads "Waiting for", not Stalled (#5412)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
NOW = 1_700_000_000.0
OLD = "2023-09-01T00:00:00Z"  # long before any moving window


@pytest.fixture
def factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import cos_values
    import factory as module

    monkeypatch.delenv("RUNNER_SERVER_URL", raising=False)
    (tmp_path / "cos.yml").write_text(
        "server: https://a.invalid\ndashboard:\n  repos: {org/app: app, org/lib: library}\n"
        "  aliases: {org/old: org/app}\n"
    )
    module.configure(cos_values.load(home=tmp_path))
    return module


def nodes(*items: dict) -> dict:
    return {"nodes": list(items), "pageInfo": {"hasNextPage": False, "endCursor": None}}


def linked(n: int, repo: str = "org/app", **k: object) -> dict:
    return {"number": n, "repository": {"nameWithOwner": repo}, **k}


def pr(n: int, base: str = "main", closes: tuple = (), **k: object) -> dict:
    """An open PR as GitHub returns it, its head branch `b<n>`."""
    return {
        "number": n,
        "title": f"pr {n}",
        "url": f"https://github.com/org/app/pull/{n}",
        "body": "",
        "isDraft": True,
        "headRefName": f"b{n}",
        "baseRefName": base,
        "isCrossRepository": False,
        "createdAt": OLD,
        "updatedAt": OLD,
        "labels": nodes(),
        "comments": nodes(),
        "closingIssuesReferences": nodes(*(linked(i) for i in closes)),
        **k,
    }


def issue(n: int, blocked: tuple = (), labels: tuple = (), **k: object) -> dict:
    """An open issue as GitHub returns it. `blocked`: the numbers, or whole nodes, of what blocks it."""
    by = [b if isinstance(b, dict) else linked(b, state="OPEN") for b in blocked]
    return {
        "number": n,
        "title": f"issue {n}",
        "url": f"https://github.com/org/app/issues/{n}",
        "createdAt": OLD,
        "updatedAt": OLD,
        "labels": nodes(*({"name": name} for name in labels)),
        "parent": None,
        "subIssuesSummary": {"total": 0, "completed": 0},
        "closedByPullRequestsReferences": nodes(),
        "blockedBy": nodes(*by),
        **k,
    }


def epic(n: int, *stories: int, **k: object) -> dict:
    below = nodes(*(linked(s, closedAt=None) for s in stories))
    total = {"total": len(stories), "completed": 0}
    return issue(n, labels=("epic",), subIssues=below, subIssuesSummary=total, **k)


def work(factory, prs=(), issues=(), lib=((), ()), manifest=()) -> dict:
    def shaped(full, prs, issues):
        found = {"open": nodes(*prs), "issues": nodes(*issues), "merged": nodes(), "refs": nodes()}
        return factory.shape_repo(full, found, {}, NOW)

    repos = [shaped("org/app", prs, issues), shaped("org/lib", *lib)]
    return factory.partition_work(list(manifest), repos, [], [], NOW)[0]


def states(w: dict) -> dict[str, str | list[str]]:
    """Each row's state, or what it waits for."""
    rows = [*w["main"], *w["parked"], *(r for g in w["other_work"] for r in g["rows"])]
    for r in rows:
        assert bool(r["waiting_for"]) is (r["state"] == "waiting")
    return {
        r["id"]: [f"{b['repo']}#{b['number']}" for b in r["waiting_for"]] or r["state"]
        for r in rows
    }


# ---- stacked PRs -----------------------------------------------------------------------------------------------


def test_a_stacked_pr_waits_for_the_pr_under_it_which_keeps_its_own_state(factory) -> None:
    w = work(factory, [pr(1), pr(2, "b1"), pr(3, "b2")])
    assert states(w) == {"pr-app-1": "stalled", "pr-app-2": ["app#1"], "pr-app-3": ["app#2"]}


def test_a_row_waits_only_when_every_open_pr_of_it_is_stacked(factory) -> None:
    one = [pr(1), pr(2), pr(3, "b1", (9,)), pr(4, "b2", (9,))]
    assert states(work(factory, one, [issue(9)]))["issue-app-9"] == ["app#1", "app#2"]
    idle = [pr(1), pr(3, "b1", (9,)), pr(4, "main", (9,))]
    assert states(work(factory, idle, [issue(9)]))["issue-app-9"] == "stalled"


def test_a_stack_inside_one_row_is_its_own_work(factory) -> None:
    inside = [pr(3, closes=(9,)), pr(4, "b3", (9,))]
    assert states(work(factory, inside, [issue(9)])) == {"issue-app-9": "stalled"}
    above = [pr(1), pr(3, "b1", (9,)), pr(4, "b3", (9,))]  # it waits for the PR outside it alone
    assert states(work(factory, above, [issue(9)]))["issue-app-9"] == ["app#1"]


def test_only_an_open_pr_of_the_same_repo_is_a_base(factory) -> None:
    elsewhere = work(factory, [pr(2, "b1")], lib=([pr(1)], ()))
    assert states(elsewhere)["pr-app-2"] == "stalled"  # another repo's, or merged: not open here
    fork = [pr(1, headRefName="main", isCrossRepository=True), pr(2)]
    assert set(states(work(factory, fork)).values()) == {"stalled"}
    # its own head has the name of the base of a PR into the fork's namesake
    assert states(work(factory, [pr(1), pr(2, "b1", isCrossRepository=True)]))["pr-app-2"] == [
        "app#1"
    ]


# ---- blocked issues --------------------------------------------------------------------------------------------


def test_a_blocked_issue_waits_for_its_open_blockers(factory) -> None:
    prs = [pr(3, closes=(9,)), pr(4, closes=(8,))]
    w = work(factory, prs, [issue(9, (8, linked(7, state="CLOSED"))), issue(8)])
    assert states(w) == {"issue-app-9": ["app#8"], "issue-app-8": "stalled"}


def test_a_closed_blocker_blocks_nothing(factory) -> None:
    w = work(factory, [pr(3, closes=(9,))], [issue(9, (linked(8, state="CLOSED"),))])
    assert states(w) == {"issue-app-9": "stalled"}


@pytest.mark.parametrize(
    "repo, name", [("org/lib", "library"), ("org/other", "other"), ("org/old", "app")]
)
def test_a_blocker_in_another_repo_is_named_and_linked(factory, repo, name) -> None:
    w = work(factory, [pr(3, closes=(9,))], [issue(9, (linked(5, repo, state="OPEN"),))])
    full = "org/app" if repo == "org/old" else repo  # an older name of a repo on the page
    url = f"https://github.com/{full}/issues/5"
    assert w["main"][0]["waiting_for"] == [{"repo": name, "number": 5, "url": url}]


def test_an_epic_waits_when_it_is_blocked_itself_but_not_for_its_own_story(factory) -> None:
    prs = [pr(3, closes=(2,))]
    assert states(work(factory, prs, [epic(1, 2, blocked=(5,)), issue(2)])) == {
        "epic-app-1": ["app#5"]
    }
    for blocked in ({"blocked": (2,)}, {}):
        found = work(factory, prs, [epic(1, 2, **blocked), issue(2, (6,))])
        assert states(found) == {"epic-app-1": "stalled"}


def test_a_manifest_entry_waits_only_when_each_open_issue_of_it_is_blocked(factory) -> None:
    entry = {"id": "x", "title": "X", "issues": ["org/app#1", "org/app#2"]}
    both = work(factory, (), [issue(1, (5,)), issue(2, (6,))], manifest=[entry])
    assert states(both) == {"x": ["app#5", "app#6"]}
    one = work(factory, (), [issue(1, (5,)), issue(2)], manifest=[entry])
    assert states(one) == {"x": "stalled"}


# ---- cycles ----------------------------------------------------------------------------------------------------


def test_what_waits_for_itself_is_stalled(factory) -> None:
    stack = [pr(1, "b2"), pr(2, "b3"), pr(3, "b1"), pr(4, "b1")]
    assert states(work(factory, stack)) == {
        **{f"pr-app-{n}": "stalled" for n in (1, 2, 3)},
        "pr-app-4": ["app#1"],  # behind the cycle, not in it
    }
    prs = [pr(3, closes=(8,)), pr(4, closes=(9,))]
    w = work(factory, prs, [issue(8, (9,)), issue(9, (8,))])
    assert states(w) == {"issue-app-8": "stalled", "issue-app-9": "stalled"}
    w = work(factory, prs, [issue(8, (9, 5)), issue(9, (8,))])
    assert states(w) == {"issue-app-8": ["app#5"], "issue-app-9": "stalled"}


def test_a_cycle_through_a_blocked_issue_and_a_stacked_pr_is_stalled(factory) -> None:
    # 8 is blocked by 9, whose only PR is stacked on the PR of 8
    prs = [pr(3, closes=(8,)), pr(4, "b3", (9,))]
    w = work(factory, prs, [issue(8, (9,)), issue(9)])
    assert states(w) == {"issue-app-8": "stalled", "issue-app-9": "stalled"}


def test_a_pr_that_does_an_issue_and_its_blocker_is_no_cycle(factory) -> None:
    w = work(factory, [pr(3, closes=(8, 9))], [issue(8, (9,)), issue(9)])
    assert states(w) == {"issue-app-8": ["app#9"], "issue-app-9": "stalled"}


# ---- the other states win --------------------------------------------------------------------------------------


def test_waiting_replaces_only_stalled(factory) -> None:
    held = work(factory, [pr(3, closes=(9,))], [issue(9, (5,), ("loop:hold",))])
    assert states(held) == {"issue-app-9": "parked"}
    merged = linked(2, mergedAt="2023-11-14T00:00:00Z")
    moved = work(factory, [pr(3, closes=(9,))], [issue(9, (5,), landed=nodes(merged))])
    assert states(moved) == {"issue-app-9": "moving"}


# ---- the page --------------------------------------------------------------------------------------------------

DOM = """
const on = {}, store = STORE, els = {};
const el = () => ({innerHTML: "", className: "", textContent: "", style: {}, classList: {toggle() {}, contains: () => false}});
globalThis.localStorage = {getItem: k => k in store ? store[k] : null, setItem: (k, v) => { store[k] = v; }};
globalThis.document = {querySelector: s => els[s] ||= el(), querySelectorAll: () => [], getElementById: () => null,
  addEventListener: (t, f) => (on[t] ||= []).push(f), activeElement: null, documentElement: el()};
globalThis.window = globalThis; globalThis.addEventListener = () => {}; globalThis.scrollTo = () => {}; globalThis.scrollY = 0;
globalThis.location = {hash: ""}; globalThis.setInterval = () => 0; globalThis.setTimeout = () => 0;
globalThis.fetch = () => new Promise(() => {});
"""


def render(w: dict, picked: str = "all") -> str:
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    page = (SCRIPTS / "factory.html").read_text()
    js = re.search(r"<script>(.*)</script>", page, re.DOTALL).group(1)
    data = {"asof": 1, "stages": ["Idea", "Spec approved", "Building"], "work": w}
    # the pill is clicked, as a user would
    click = (
        "on.click.forEach(f => f({target: {classList: {contains: () => false}, closest: s => "
        f"s === '[data-filter]' ? {{dataset: {{filter: '{picked}'}}}} : null}}}}));"
    )
    show = f"D = {json.dumps(data)}; STAGES = D.stages; render(); {click}"
    out = "process.stdout.write(document.querySelector('#app').innerHTML);"
    done = subprocess.run(
        ["node", "-e", DOM.replace("STORE", "{}") + js + show + out],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_the_page_links_what_a_row_waits_for_and_counts_and_filters_it_apart(factory) -> None:
    prs = [pr(3, closes=(9,)), pr(4, closes=(8,)), pr(5, closes=(7,))]
    w = work(factory, prs, [issue(9, (8, 6)), issue(8), issue(7)])
    assert [r["state"] for r in w["main"]] == ["stalled", "stalled", "waiting"]
    html = render(w)
    link = (
        '<a href="https://github.com/org/app/issues/{0}" target="_blank" rel="noopener">app#{0}</a>'
    )
    assert f"Waiting for {link.format(8)}, {link.format(6)}</span>" in html
    assert 'data-filter="stalled" aria-pressed="false">Stalled (2)<' in html
    assert 'data-filter="waiting" aria-pressed="false">Waiting (1)<' in html
    assert "2 stalled · 1 waiting" in html
    shown = re.findall(r'<details class="init [^>]*id="init-([^"]+)"', render(w, "waiting"))
    assert shown == ["issue-app-9"]
    assert "waiting" not in re.search(r"Active initiatives<br>([^<]*)", render(work(factory)))[1]


# ---- the queries ----------------------------------------------------------------------------------------------


def test_the_live_queries_carry_the_new_fields_with_no_error(
    factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A whole pass through a `gh` that, like GitHub, returns only the fields a query asks for, a page at a time."""
    pages = {
        "issues": [nodes(issue(9, (8,))), nodes(issue(8))],
        "open": [nodes(pr(1), pr(3, closes=(9,))), nodes(pr(2, "b1"), pr(4, closes=(8,)))],
    }

    def run(cmd, **kwargs):
        args = dict(a.split("=", 1) for a in cmd[4::2])
        query, at = args["query"], int(args.get("cursor", 0))
        key = {factory.GQL_ISSUES: "issues", factory.GQL_OPEN_PRS: "open"}.get(query)
        data = {"tracked": nodes(), "held": nodes(), "repository": {}}
        if key is None:
            data["repository"] = {"done": nodes(), "merged": nodes(), "refs": nodes()}
        elif args["n"] == "app":
            asked = set(re.findall(r"\w+", query))
            found = [{k: v for k, v in n.items() if k in asked} for n in pages[key][at]["nodes"]]
            more = {"hasNextPage": at == 0, "endCursor": "1"}
            data["repository"] = {key: {"nodes": found, "pageInfo": more}}
        else:
            data["repository"] = {key: nodes()}
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"data": data}), stderr="")

    class Og:
        def call(self, method: str, path: str) -> dict:
            return {"data": [], "hosts": [], "scheduled_tasks": []}

    monkeypatch.setattr(factory.subprocess, "run", run)
    monkeypatch.setattr(factory, "limits", lambda *a: {})
    monkeypatch.setattr(factory, "spend", lambda: None)
    monkeypatch.setattr(factory.factory_asks, "store", lambda home: factory.factory_asks.CARDS)
    data = factory.collect(Og(), lambda e: "", {}, NOW)

    assert data["errors"] == {}
    assert states(data["work"]) == {
        "issue-app-9": ["app#8"],
        "issue-app-8": "stalled",
        "pr-app-1": "stalled",
        "pr-app-2": ["app#1"],
    }
    assert "blockedBy(first:50){nodes{number state repository{nameWithOwner}}}" in factory.ISSUE
    assert "baseRefName isCrossRepository" in factory.GQL_OPEN_PRS
