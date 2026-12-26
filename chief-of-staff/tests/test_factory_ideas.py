"""Exclude `idea`-labelled issues from active/backlog/epics and show them in a collapsed Ideas section."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
NOW = 1_700_000_000.0
STAMP = "2023-11-14T22:00:00Z"


@pytest.fixture
def factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import cos_values
    import factory as module

    monkeypatch.delenv("RUNNER_SERVER_URL", raising=False)
    (tmp_path / "cos.yml").write_text(
        "server: https://a.invalid\ndashboard:\n  repos: {org/app: app}\n"
    )
    module.configure(cos_values.load(home=tmp_path))
    return module


def nodes(*items: dict) -> dict:
    return {"nodes": list(items), "pageInfo": {"hasNextPage": False, "endCursor": None}}


def raw_issue(
    number: int,
    labels: list[str] | None = None,
    *,
    title: str | None = None,
    parent: int | None = None,
    total: int = 0,
    completed: int = 0,
    prs: list[int] | None = None,
) -> dict:
    return {
        "number": number,
        "title": title or f"Issue {number}",
        "url": f"https://github.com/org/app/issues/{number}",
        "createdAt": STAMP,
        "updatedAt": STAMP,
        "labels": {"nodes": [{"name": name} for name in (labels or [])]},
        "parent": {"number": parent, "repository": {"nameWithOwner": "org/app"}}
        if parent
        else None,
        "subIssuesSummary": {"total": total, "completed": completed},
        "subIssues": {"nodes": []},
        "issueFieldValues": {"nodes": []},
        "approvals": {"nodes": []},
        "landed": {"nodes": []},
        "closedByPullRequestsReferences": {
            "nodes": [
                {"number": n, "repository": {"nameWithOwner": "org/app"}} for n in (prs or [])
            ]
        },
        "blockedBy": {"nodes": []},
    }


def raw_repo(issues: list[dict], held: list[dict] | None = None) -> dict:
    return {
        "issues": nodes(*issues),
        "open": nodes(),
        "merged": {"nodes": []},
        "done": {"nodes": []},
        "refs": {"nodes": []},
        "tracked": {"nodes": []},
        "held": {"nodes": held or []},
    }


def test_is_idea_case_insensitive(factory) -> None:
    assert factory.is_idea({"labels": ["idea"]}) is True
    assert factory.is_idea({"labels": ["Idea"]}) is True
    assert factory.is_idea({"labels": ["IDEA", "epic"]}) is True
    assert factory.is_idea({"labels": ["kind:bug", "approved:spec"]}) is False
    assert factory.is_idea({"labels": []}) is False
    assert factory.is_idea({}) is False


def test_shape_repo_separates_idea_issues_and_deduplicates(factory) -> None:
    idea_only = raw_issue(1, ["idea"], title="Someday thought")
    idea_combo = raw_issue(
        2,
        ["Idea", "epic", "approved:spec", "loop:hold", "needs-owner"],
        title="Idea epic",
        total=3,
    )
    active_epic = raw_issue(10, ["epic"], title="Real epic", total=1)
    idea_child = raw_issue(11, ["IDEA"], title="Idea child", parent=10)
    normal_issue = raw_issue(12, [], title="Open question")
    specd_issue = raw_issue(13, ["approved:spec"], title="Ready issue")

    shaped = factory.shape_repo(
        "org/app",
        raw_repo(
            [idea_only, idea_combo, active_epic, idea_child, normal_issue, specd_issue],
            held=[idea_combo],
        ),
        {},
        NOW,
    )

    assert [i["number"] for i in shaped["issues"]] == [10, 12, 13]
    assert [i["number"] for i in shaped["ideas"]] == [1, 2, 11]

    epic = next(i for i in shaped["issues"] if i["number"] == 10)
    # The idea-labelled child must not roll up into the epic's open children or next step.
    assert epic["children"] == []
    assert epic.get("next", "") == ""
    assert epic["status"] is None


def test_owner_backlog_and_partition_exclude_idea_issues(factory) -> None:
    idea_held = raw_issue(2, ["idea", "loop:hold", "epic", "approved:spec"], total=1)
    real_held = raw_issue(3, ["loop:hold"], title="Real held issue")
    real_ready = raw_issue(4, ["approved:spec"], title="Real ready issue")

    shaped = factory.shape_repo(
        "org/app",
        raw_repo([idea_held, real_held, real_ready]),
        {},
        NOW,
    )
    assert [b["number"] for b in factory.owner_backlog([shaped])] == [3]

    # Defense in depth: even when passed directly inside repo["issues"], idea issues are excluded.
    raw_shaped = {
        "full": "org/app",
        "repo": "app",
        "prs": [],
        "issues": [
            {
                "number": 20,
                "title": "Direct idea epic",
                "url": "https://github.com/org/app/issues/20",
                "labels": ["Idea", "epic", "approved:spec", "loop:hold", "needs-owner"],
                "epic": True,
                "stage": "Spec approved",
                "progress": [0, 1],
                "needs_owner": True,
                "updated": STAMP,
                "created": STAMP,
            },
            {
                "number": 21,
                "title": "Real held",
                "url": "https://github.com/org/app/issues/21",
                "labels": ["loop:hold"],
                "epic": False,
                "stage": "Idea",
                "progress": [0, 0],
                "needs_owner": False,
                "updated": STAMP,
                "created": STAMP,
            },
            {
                "number": 22,
                "title": "Real ready",
                "url": "https://github.com/org/app/issues/22",
                "labels": ["approved:spec"],
                "epic": False,
                "stage": "Spec approved",
                "progress": [0, 0],
                "needs_owner": False,
                "updated": STAMP,
                "created": STAMP,
            },
        ],
        "merged": [],
        "completed": [],
        "tags": [],
    }
    assert [b["number"] for b in factory.owner_backlog([raw_shaped])] == [21]

    work, _ = factory.partition_work([], [raw_shaped], [], [], NOW)
    assert work["main"] == []
    assert work["parked"] == []
    assert work["unstarted_epics"] == []
    ready_nums = [i["number"] for g in work["ready"] for i in g["items"]]
    assert ready_nums == [22]


DOM = r"""
const el = () => ({innerHTML:"", textContent:"", className:"", style:{}, hidden:false, dataset:{},
  addEventListener(){}, classList:{toggle(){}, contains:()=>false}, setAttribute(){}, querySelectorAll:()=>[]});
const els = {"#app": el(), "#head-r": el()};
const document = {querySelector: s => els[s] || null, querySelectorAll: () => [], addEventListener(){}};
const location = {hash:"", href:""};
const localStorage = {getItem:()=>null, setItem(){}};
const window = {addEventListener(){}};
const fetch = () => new Promise(()=>{});
const setInterval = () => 0;
"""


def render_page(data: dict) -> str:
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    page = (SCRIPTS / "factory.html").read_text()
    js = re.search(r"<script>(.*)</script>", page, re.DOTALL).group(1)
    show = f"D = {json.dumps(data)}; STAGES = D.stages; render();"
    out = "process.stdout.write(document.querySelector('#app').innerHTML);"
    done = subprocess.run(
        ["node", "-e", DOM + js + show + out],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_html_renders_collapsed_ideas_section_and_excludes_from_active() -> None:
    data = {
        "asof": NOW,
        "stages": ["Idea", "Spec approved", "Building", "Verifying", "Queued", "Shipped"],
        "action_queue": {"asks": [], "backlog": [], "held_prompts": [], "parked": {}},
        "work": {"main": [], "parked": [], "other_work": [], "caps": [], "ready": []},
        "sessions": [],
        "hosts": [],
        "ideas": [
            {
                "repo": "app",
                "number": 42,
                "title": "Blue sky idea",
                "url": "https://github.com/org/app/issues/42",
                "labels": ["idea"],
                "updated": STAMP,
            }
        ],
        "repos": [
            {
                "repo": "app",
                "full": "org/app",
                "prs": [],
                "issues": [
                    {
                        "number": 43,
                        "title": "Regular question",
                        "url": "https://github.com/org/app/issues/43",
                        "labels": [],
                        "epic": False,
                        "stage": "Idea",
                        "progress": [0, 0],
                        "needs_owner": False,
                        "prs": [],
                        "sessions": [],
                        "updated": STAMP,
                    }
                ],
                "ideas": [],
                "merged": [],
                "completed": [],
                "tags": [],
            }
        ],
    }
    html = render_page(data)
    assert '<details class="fold" id="ideas"><summary>Ideas (1)</summary>' in html
    assert '<details class="fold" id="ideas" open' not in html
    assert html.count("Blue sky idea") == 1
    assert "Regular question" in html
    assert "Ideas and open questions (1)" in html


def test_html_omits_ideas_section_when_empty() -> None:
    data = {
        "asof": NOW,
        "stages": ["Idea", "Spec approved", "Building", "Verifying", "Queued", "Shipped"],
        "action_queue": {"asks": [], "backlog": [], "held_prompts": [], "parked": {}},
        "work": {"main": [], "parked": [], "other_work": [], "caps": [], "ready": []},
        "sessions": [],
        "hosts": [],
        "ideas": [],
        "repos": [
            {
                "repo": "app",
                "full": "org/app",
                "prs": [],
                "issues": [],
                "ideas": [],
                "merged": [],
                "completed": [],
                "tags": [],
            }
        ],
    }
    html = render_page(data)
    assert 'id="ideas"' not in html
    assert 'id="ideas-zone"' not in html


def test_html_defense_in_depth_for_idea_label_inside_repo_issues() -> None:
    data = {
        "asof": NOW,
        "stages": ["Idea", "Spec approved", "Building", "Verifying", "Queued", "Shipped"],
        "action_queue": {"asks": [], "backlog": [], "held_prompts": [], "parked": {}},
        "work": {"main": [], "parked": [], "other_work": [], "caps": [], "ready": []},
        "sessions": [],
        "hosts": [],
        "repos": [
            {
                "repo": "app",
                "full": "org/app",
                "prs": [],
                "issues": [
                    {
                        "number": 99,
                        "title": "Hidden idea epic",
                        "url": "https://github.com/org/app/issues/99",
                        "labels": ["IDEA", "epic", "needs-owner"],
                        "epic": True,
                        "stage": "Idea",
                        "progress": [0, 0],
                        "needs_owner": True,
                        "prs": [],
                        "sessions": [],
                        "updated": STAMP,
                    }
                ],
                "merged": [],
                "completed": [],
                "tags": [],
            }
        ],
    }
    html = render_page(data)
    assert '<details class="fold" id="ideas"><summary>Ideas (1)</summary>' in html
    assert html.count("Hidden idea epic") == 1
    assert "need you" not in html
    assert "Epics (" not in html


def test_idea_sub_issue_excluded_from_parent_epic_stories(factory) -> None:
    epic_raw = raw_issue(
        10,
        ["epic"],
        title="Parent epic",
        total=2,
        completed=1,
    )
    epic_raw["subIssues"] = {
        "nodes": [
            {
                "number": 11,
                "closedAt": None,
                "repository": {"nameWithOwner": "org/app"},
            },
            {
                "number": 12,
                "closedAt": STAMP,
                "repository": {"nameWithOwner": "org/app"},
            },
        ]
    }
    idea_child = raw_issue(11, ["idea"], title="Speculative idea child", parent=10)

    shaped = factory.shape_repo("org/app", raw_repo([epic_raw, idea_child]), {}, NOW)
    assert [i["number"] for i in shaped["ideas"]] == [11]
    assert [i["number"] for i in shaped["issues"]] == [10]

    epic = shaped["issues"][0]
    assert [s["number"] for s in epic["stories"]] == [12]
    assert epic["children"] == []
    assert epic["progress"] == [1, 1]

    work, _ = factory.partition_work([], [shaped], [], [], NOW)
    assert len(work["main"]) == 1
    row = work["main"][0]
    assert row["stories"] == [1, 1]
    assert row["state"] == "all_stories_done"

    # Defense in depth: even when an idea ref still appears in repo["issues"][*]["stories"],
    # factory_work excludes it from the epic's story tree.
    direct_shaped = {
        "full": "org/app",
        "repo": "app",
        "prs": [],
        "issues": [
            {
                "number": 20,
                "title": "Direct epic",
                "url": "https://github.com/org/app/issues/20",
                "labels": ["epic"],
                "epic": True,
                "stage": "Idea",
                "progress": [0, 0],
                "children": [],
                "stories": [{"repo": "org/app", "number": 21, "closed_at": None}],
                "needs_owner": False,
                "updated": STAMP,
                "created": STAMP,
            }
        ],
        "ideas": [
            {
                "number": 21,
                "title": "Direct idea sub-issue",
                "url": "https://github.com/org/app/issues/21",
                "labels": ["idea"],
                "updated": STAMP,
            }
        ],
        "merged": [],
        "completed": [],
        "tags": [],
    }
    direct_work, _ = factory.partition_work([], [direct_shaped], [], [], NOW)
    assert direct_work["main"] == []
    assert [e["number"] for e in direct_work["unstarted_epics"]] == [20]
