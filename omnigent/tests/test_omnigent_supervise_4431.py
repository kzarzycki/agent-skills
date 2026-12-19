"""#4431: the `approved:spec` watch raises no issue a merged closing PR, an open draft PR or a multi-issue lead title
already covers, and still raises a genuinely undispatched one."""

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401
from test_omnigent_queue_rejects import acts, fleet, omnigent_agent, run
from test_omnigent_supervise_3195 import RepoGitHub, _issue, _pr

SPEC = ("approved:spec",)


def _ref(
    number: int, *, state: str, merged: bool = False, body: str = "", repo: str = "o/r"
) -> dict:
    """A `cross-referenced` timeline event whose source is PR ``number``."""
    return {
        "event": "cross-referenced",
        "source": {
            "type": "issue",
            "issue": {
                "number": number,
                "title": f"PR {number}",
                "body": body,
                "state": state,
                "draft": state == "open",
                "repository": {"full_name": repo},
                "pull_request": {"merged_at": "2026-12-01T00:00:00Z" if merged else None},
            },
        },
    }


# --- pr_builds: the timeline read ---


@pytest.mark.parametrize(
    "body",
    [
        "Closes #7",
        "Implements #7",
        "fixes o/r#7",
        "Resolved: r#7",
        "closes https://github.com/o/r/issues/7",
    ],
)
def test_a_merged_pr_that_closes_the_issue_builds_it(body: str) -> None:
    assert omnigent_agent.pr_builds([_ref(9, state="closed", merged=True, body=body)], "o/r", 7)


@pytest.mark.parametrize(
    ("event", "why"),
    [
        (
            _ref(9, state="closed", merged=True, body="Found while #7"),
            "a merged PR that only mentions it",
        ),
        (_ref(9, state="closed", merged=True, body="Closes #70"), "another issue's number"),
        (_ref(9, state="closed", body="Closes #7"), "a closed PR that never merged"),
        (_ref(9, state="open", repo="x/y"), "another repo's PR"),
        (
            {"event": "cross-referenced", "source": {"issue": {"state": "open"}}},
            "an issue, not a PR",
        ),
    ],
)
def test_what_builds_nothing(event: dict, why: str) -> None:
    assert not omnigent_agent.pr_builds([event], "o/r", 7), why


def test_an_open_draft_pr_or_a_hand_linked_pr_builds_it() -> None:
    assert omnigent_agent.pr_builds([_ref(9, state="open")], "o/r", 7)
    assert omnigent_agent.pr_builds([{"event": "connected"}], "o/r", 7)
    assert not omnigent_agent.pr_builds(
        [{"event": "connected"}, {"event": "disconnected"}], "o/r", 7
    )


# --- issue_refs: multi-issue lead titles ---


@pytest.mark.parametrize(
    "title",
    [
        "Lead: o/r#101 & #102",
        "Lead: o/r#101/#102",
        "Lead: o/r#101, #102",
        "Lead: r#101 (P1) & #102",
        "Lead: https://github.com/o/r/issues/101 & #102",
    ],
)
def test_a_lead_title_naming_its_repo_once_covers_every_issue_it_lists(title: str) -> None:
    """Even where a bare `#N` alone wouldn't count (a lead in another workspace), it continues the list a ref of the
    repo opened."""
    assert omnigent_agent.issue_refs(title, "o/r", allow_bare=False) == {101, 102}
    assert omnigent_agent.issue_refs(title, "o/r") == {101, 102}


def test_a_list_another_repo_opens_stays_out_where_bare_refs_do() -> None:
    assert omnigent_agent.issue_refs("Lead: x/y#101 & #102", "o/r", allow_bare=False) == set()
    assert omnigent_agent.issue_refs("Lead: other#101 & #102", "o/r", allow_bare=False) == set()
    assert omnigent_agent.issue_refs("Lead: #101 & #102", "o/r", allow_bare=False) == set()
    assert omnigent_agent.issue_refs("Lead: #101/#102", "o/r") == {101, 102}


# --- approved_specs, and the supervisor end to end ---


def test_built_is_asked_only_of_an_issue_about_to_be_raised() -> None:
    asked: list[int] = []

    def built(n: int) -> bool:
        asked.append(n)
        return n == 2

    events = omnigent_agent.approved_specs(
        "o/r",
        {},
        issues=[_issue(1, labels=SPEC), _issue(2, labels=SPEC), _issue(3, labels=SPEC)],
        open_prs=[_pr(9, "Build", body="Closes #1")],
        built=built,
    )
    assert [line for _, line in events] == [
        "o/r: issue #3 has `approved:spec` with no open PR or active lead: dispatch its build"
    ]
    assert asked == [2, 3]


def test_the_watch_skips_merged_draft_and_multi_issue_lead_cases_and_raises_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = base.follows(tmp_path, "lead1")
    og = base.Leads(lead1=[base.told("brief", 60)])
    og.base = (
        "https://omnigent.test"  # lead_owned compares a `Session:` link's server to it (#4721)
    )
    og.snaps["lead1"] = {"title": "Lead: o/r#103/#104 & #105"}
    # the lead works in another checkout, so a bare `#N` alone would not count for o/r
    monkeypatch.setattr(omnigent_agent, "workspace_repo", lambda _og, _sid: "o/other")
    gh = RepoGitHub(monkeypatch)
    gh.issues = [_issue(n, f"Spec {n}", labels=SPEC) for n in (101, 102, 103, 104, 105, 106)]
    gh.timelines = {
        101: [
            _ref(501, state="closed", merged=True, body="Implements #101")
        ],  # left open for sign-off
        102: [_ref(502, state="open")],  # a draft that names it, linked by hand
        106: [_ref(506, state="closed", merged=True, body="Found while #106")],
    }
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True, stall_repos=("o/r",))
    told = acts(og, "approved:spec")
    assert len(told) == 1 and "#106" in told[0]
    assert not any(f"#{n}" in told[0] for n in (101, 102, 103, 104, 105))


def test_an_unread_timeline_waits_for_a_later_poll(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, og = fleet(tmp_path)
    gh = RepoGitHub(monkeypatch)
    gh.issues = [_issue(301, labels=SPEC)]
    served = gh.gh

    def down(*args: str, timeout: float = 0) -> str:
        if any("/timeline" in a for a in args):
            raise omnigent_agent.Fail("gh api: HTTP 502")
        return served(*args, timeout=timeout)

    monkeypatch.setattr(omnigent_agent, "gh", down)
    run(og, registry, monkeypatch, 2)
    assert acts(og, "approved:spec") == []
