"""#5331: what ties work to an initiative, where alerts go, whose words a row shows, and whose ask it is. Each test
collects a whole page from what Omnigent and GitHub answer."""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
NOW = 1_700_000_000.0
LINK = "https://agents.example.invalid/c/"
PM, LEAD, OTHER, WORKER = "a" * 32, "b" * 32, "c" * 32, "d" * 32
CONFIG = f"""server: https://agents.example.invalid
cos_session: {"e" * 32}
managers:
  - {{scope: [acme/app], registry: a.registry, board: boards/a.md, session: {"f" * 32}}}
dashboard:
  repos: {{acme/app: app, acme/lib: lib}}
  aliases: {{acme/old: acme/lib}}
"""


def at(days: float) -> str:
    return dt.datetime.fromtimestamp(NOW - days * 86400, dt.UTC).isoformat()


def nodes(*found: object) -> dict:
    return {"nodes": list(found)}


def in_repo(n: int, full: str = "acme/app", **k: object) -> dict:
    return {"number": n, "repository": {"nameWithOwner": full}, **k}


def issue(n: int, session: str = "", **k: object) -> dict:
    field = {"value": LINK + session, "field": {"name": "Session"}}
    return {
        "number": n,
        "title": f"issue {n}",
        "url": f"https://github.com/acme/app/issues/{n}",
        "createdAt": at(9),
        "updatedAt": at(0),
        "labels": nodes(),
        "parent": None,
        "subIssuesSummary": {"total": 0, "completed": 0},
        "closedByPullRequestsReferences": nodes(),
        "issueFieldValues": nodes(*[field] * bool(session)),
        **k,
    }


def pr(n: int, body: str = "", *closes: int, owner: str = "", **k: object) -> dict:
    return {
        "number": n,
        "title": f"pr {n}",
        "url": f"https://github.com/acme/app/pull/{n}",
        "body": body,
        "isDraft": True,
        "createdAt": at(9),
        "updatedAt": at(0),
        "labels": nodes(),
        "comments": nodes(*[{"body": f"Owner: {LINK}{owner}"}] * bool(owner)),
        "closingIssuesReferences": nodes(*(in_repo(c) for c in closes)),
        **k,
    }


def session(sid: str, title: str, up: str = "", status: str = "idle", **labels: str) -> dict:
    """Label names are given with `__` for a dot."""
    made = {k.replace("__", "."): v for k, v in labels.items()}
    made |= {"omni.created_by": up} if up else {}
    row = {"id": sid, "title": title, "status": status, "labels": made, "updated_at": NOW}
    return {**row, "created_at": NOW - 9000}


def card(sid: str) -> dict:
    """An open question of session `sid` whose starter named no item."""
    return {
        "elicitation_id": f"question_{sid[:4]}",
        "params": {
            "target_session_id": sid,
            "ask_user_question": {"questions": [{"question": "Which one?", "options": []}]},
        },
    }


@pytest.fixture
def collect(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    sys.path.insert(0, str(SCRIPTS))
    import cos_values
    import factory

    monkeypatch.delenv("RUNNER_SERVER_URL", raising=False)
    (tmp_path / "cos.yml").write_text(CONFIG)
    factory.configure(cos_values.load(home=tmp_path))
    monkeypatch.setattr(factory, "limits", lambda *a: {})
    monkeypatch.setattr(factory, "spend", lambda: None)
    monkeypatch.setattr(factory.factory_asks, "store", lambda home: factory.factory_asks.CARDS)

    def page(sessions=(), issues=(), prs=(), merged=(), lib=None, cards=None) -> dict:
        """`cards`: the session whose copy is read -> the cards it holds."""
        held = cards or {}

        class Og:
            def call(self, method: str, path: str) -> dict:
                if path.startswith("/v1/sessions"):
                    counted = lambda s: {
                        **s,
                        "pending_elicitations_count": len(held.get(s["id"], [])),
                    }
                    return {"data": [counted(s) for s in sessions]}
                return {"hosts": [], "scheduled_tasks": []}

            def info(self, sid: str) -> dict:
                return {"pending_elicitations": held.get(sid, [])}

        def raw(issues, prs, merged=()) -> dict:
            found = {"issues": nodes(*issues), "open": nodes(*prs), "merged": nodes(*merged)}
            return {**found, "refs": nodes()}

        hub = {"at": NOW, "acme/app": raw(issues, prs, merged), "acme/lib": raw(*(lib or ((), ())))}
        return factory.collect(Og(), lambda e: "", hub, NOW)

    return page


def rows(data: dict) -> dict[str, dict]:
    w = data["work"]
    return {
        r["id"]: r
        for r in [*w["main"], *w["parked"], *(r for g in w["other_work"] for r in g["rows"])]
    }


def main(data: dict) -> set[str]:
    return {r["id"] for r in data["work"]["main"]}


def sessions_in(row: dict) -> set[str]:
    return {s["id"] for s in row["sessions"]}


def prs_in(row: dict) -> list[int]:
    return [p["number"] for p in row["prs"]]


# ---- 1. what ties work to an issue -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body, tied",
    [
        ("Closes #8", True),
        ("fixes: #8", True),
        ("- Resolves acme/app#8", True),
        ("Summary\n\n**Part of #8**", True),
        ("Part of [#8](https://github.com/acme/app/issues/8)", True),
        ("Part of https://github.com/acme/app/issues/8", True),
        ("Closes #7, part of #8", True),
        ("See #8, a follow-up to acme/app#8", False),
        ("#8", False),
        ("This is not part of #8", False),
        ("> Part of #8", False),
        ("<!-- Closes #8 -->", False),
        ("```\nCloses #8\n```", False),
        ("Prefixes #8", False),
        ("Part of acme/lib#8", False),
        ("Part of #80", False),
        (None, False),
    ],
)
def test_only_a_declaring_line_ties_a_pr_to_an_issue(collect, body: str | None, tied: bool) -> None:
    data = collect(issues=[issue(8, LEAD)], prs=[pr(50, body)], sessions=[session(LEAD, "lead")])
    found = rows(data)
    assert prs_in(found["issue-app-8"]) == ([50] if tied else [])
    assert ("pr-app-50" in found) is not tied


def test_a_pr_that_mentions_an_unrelated_issue_stays_with_its_own(collect) -> None:
    data = collect(
        [session(LEAD, "Lead one", omni__role="lead"), session(OTHER, "Lead two")],
        [issue(8, LEAD), issue(9, OTHER)],
        [pr(50, "Closes #8\n\nSee #9 and acme/app#9.", 8, title="like #9", owner=LEAD)],
    )
    found = rows(data)
    assert prs_in(found["issue-app-8"]) == [50] and prs_in(found["issue-app-9"]) == []
    assert sessions_in(found["issue-app-8"]) == {LEAD}
    assert sessions_in(found["issue-app-9"]) == {OTHER}


@pytest.mark.parametrize(
    "pm, labels",
    [
        (PM, {"omni__role": "pm"}),
        (PM, {"title": "PM"}),
        ("e" * 32, {}),  # cos.yml's `cos_session`
        ("f" * 32, {}),  # a manager's `session` there
    ],
    ids=["role", "title", "cos_session", "manager"],
)
def test_a_coordinators_children_stay_on_their_own_issues(collect, pm: str, labels: dict) -> None:
    """The coordinator holds issue 7, and its own list of items is copied to all it starts."""
    title = labels.pop("title", "Acme desk")
    items = {"inherit__work_items": "acme/app#7 acme/app#8 acme/app#9"}
    data = collect(
        [
            session(pm, title, **labels, **items),
            session(LEAD, "Lead one", pm, omni__role="lead", **items),
            session(OTHER, "Lead two", pm, omni__role="lead", **items),
            session(WORKER, "w", LEAD, omni__role="worker", **items),
        ],
        [issue(7, pm), issue(8, LEAD), issue(9, OTHER)],
        [pr(50, "", 8), pr(51, "", 9), pr(52, "", owner=pm)],
    )
    found = rows(data)
    assert {i: (sessions_in(r), prs_in(r)) for i, r in found.items()} == {
        "issue-app-8": ({LEAD, WORKER}, [50]),
        "issue-app-9": ({OTHER}, [51]),
        "pr-app-52": (set(), [52]),
    }
    by_number = {i["number"]: i["claim"] for i in data["repos"][0]["issues"]}
    assert by_number[7] == "claimed"  # by the coordinator itself


def test_a_session_with_no_claim_is_not_tied_through_a_coordinator(collect) -> None:
    below = "9" * 32
    data = collect(
        [
            session(LEAD, "Lead one"),
            session(PM, "PM", LEAD),
            session(OTHER, "Chief of Staff"),
            session(WORKER, "worker", PM),
            session(below, "worker", OTHER),
        ],
        [issue(8, LEAD), issue(9, OTHER)],
        [pr(51, "", 9)],
    )
    found = rows(data)
    assert sessions_in(found["issue-app-8"]) == {LEAD}
    assert sessions_in(found["issue-app-9"]) == set()
    assert {f"sess-{WORKER[:12]}", f"sess-{below[:12]}"} <= set(found)


@pytest.mark.parametrize("body", ["Part of #77", "See #8"])
def test_a_lead_that_started_another_issues_lead_keeps_only_its_own_team(
    collect, body: str
) -> None:
    data = collect(
        [
            session(LEAD, "Lead one", omni__role="lead"),
            session(WORKER, "w", LEAD, omni__role="worker"),
            session(OTHER, "Lead two", LEAD, omni__role="lead"),
            session("9" * 32, "v", OTHER, omni__role="verifier"),
            session("8" * 32, "Lead three", LEAD, omni__role="lead", omni__pr="acme/app#60"),
        ],
        [issue(8, LEAD), issue(9, OTHER)],
        [pr(60, body)],
    )
    found = rows(data)
    assert sessions_in(found["issue-app-8"]) == {LEAD, WORKER}
    assert sessions_in(found["issue-app-9"]) == {OTHER, "9" * 32}
    assert sessions_in(found[f"sess-{'8' * 12}"]) == {"8" * 32}
    assert prs_in(found["issue-app-8"]) == []


def test_a_workers_pr_that_declares_nothing_shows_with_its_lead(collect) -> None:
    team = [session(LEAD, "Lead one"), session(WORKER, "w", LEAD, omni__pr="acme/app#60")]
    [row] = collect(team, [issue(8, LEAD)], [pr(60)])["work"]["main"]
    assert (row["id"], prs_in(row), sessions_in(row)) == ("issue-app-8", [60], {LEAD, WORKER})


def test_a_pr_that_declares_another_issue_does_not_follow_its_session(collect) -> None:
    both = {"omni__role": "lead", "inherit__work_items": "acme/app#8 acme/app#60 acme/app#61"}
    data = collect([session(LEAD, "Lead one", **both)], [issue(8)], [pr(60, "Part of #77"), pr(61)])
    assert prs_in(rows(data)["issue-app-8"]) == [61] and "pr-app-60" in rows(data)


@pytest.mark.parametrize("title, tied", [("Lead: app#8", True), ("Compare with app#8", False)])
def test_a_title_claims_an_issue_only_for_a_lead_worker_or_verifier(
    collect, title: str, tied: bool
) -> None:
    data = collect([session(LEAD, title)], [issue(8)])
    assert ("issue-app-8" in main(data)) is tied


def test_a_number_in_another_repo_is_another_item(collect) -> None:
    closing = nodes(in_repo(50, "acme/lib"))
    merged = nodes(in_repo(51, "acme/lib", mergedAt=at(1)))
    data = collect(
        [session(LEAD, "Lead one", omni__pr="acme/app#51")],
        issues=[issue(8, closedByPullRequestsReferences=closing, landed=merged), issue(9)],
        prs=[
            pr(50),
            pr(51),
            pr(52, closingIssuesReferences=nodes(in_repo(9, "acme/lib"))),
            pr(53, "Part of acme/old#5"),
        ],
        lib=([issue(5), issue(9)], [pr(50, closingIssuesReferences=nodes(in_repo(8)))]),
    )
    found = rows(data)
    lone = found.pop(f"sess-{LEAD[:12]}")
    assert {i: [(p["repo"], p["number"]) for p in r["prs"]] for i, r in found.items()} == {
        "issue-app-8": [("lib", 50)],
        "issue-lib-5": [("app", 53)],
        "issue-lib-9": [("app", 52)],
        "pr-app-50": [("app", 50)],
        "pr-app-51": [("app", 51)],
    }
    assert found["issue-app-8"]["state"] == "moving"  # the other repo's merged PR is its progress
    assert lone["last_progress_at"] is None  # and not that of the PR with its number here


def test_a_merged_part_of_an_epic_is_its_progress(collect) -> None:
    epic = issue(1, labels=nodes({"name": "epic"}), subIssuesSummary={"total": 2, "completed": 0})
    for body, state in (("Part of #1", "moving"), ("See #1", "stalled")):
        [row] = collect(issues=[epic], merged=[pr(40, body, mergedAt=at(3))])["work"]["main"]
        assert row["state"] == state


# ---- 2. alerts and one-offs --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "title, labels",
    [
        ("alert: worker down on app#8", {}),
        ("Alert: disk", {"omni__role": "direct"}),
        ("job: weekly report", {}),
        ("one-off: tidy", {"omnigent__keep": "wanted"}),
        ("Weekly report", {"omnigent__scheduled_task_origin": "task1", "omni__role": "direct"}),
    ],
)
def test_alerts_and_one_off_runs_are_other_work(collect, title: str, labels: dict) -> None:
    owners = session(OTHER, "Notes on alert: rules")
    data = collect([session(LEAD, title, status="running", **labels), owners], [issue(8)])
    assert main(data) == {f"sess-{OTHER[:12]}"}
    [group] = [g for g in data["work"]["other_work"] if g["rows"]]
    assert group["key"] == "other" and sessions_in(group["rows"][0]) == {LEAD}


def test_an_alert_does_not_show_in_the_row_of_the_session_above_it(collect) -> None:
    data = collect([session(LEAD, "Notes"), session(OTHER, "alert: disk", LEAD)])
    assert sessions_in(rows(data)[f"sess-{LEAD[:12]}"]) == {LEAD}
    assert f"sess-{OTHER[:12]}" in rows(data) and len(main(data)) == 1


# ---- 3. whose words a row shows ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "line, shown",
    [
        ("Self-compact prompt: keep the open items", ""),
        ("[System: session x ended its turn (completed).]", ""),
        ("  [system: notice]", ""),
        ("<system-reminder>be brief</system-reminder>", ""),
        ("The self-compact plugin sent a message: Context is 75% full", ""),
        ("This session is being continued from a previous conversation", ""),
        ("Fixing the [System: x] parser", "Fixing the [System: x] parser"),
        ("DONE: merged", "DONE: merged"),
    ],
)
def test_an_internal_prompt_is_no_summary(collect, line: str, shown: str) -> None:
    older = {**session(WORKER, "w", LEAD, status__line="an older word"), "updated_at": NOW - 9}
    data = collect([session(LEAD, "Lead one", status__line=line), older])
    assert [r["summary"] for r in data["work"]["main"]] == [shown]


# ---- 4. whose ask it is ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("read_from", [LEAD, PM], ids=["its-own-copy", "the-coordinators-copy"])
def test_an_ask_on_a_session_marks_the_initiative_it_works_on(collect, read_from: str) -> None:
    data = collect(
        [session(PM, "PM"), session(LEAD, "Lead one", PM, "running")],
        [issue(8, LEAD), issue(9, OTHER)],
        [pr(50, "", 8), pr(51, "", 9)],
        cards={read_from: [card(LEAD)]},
    )
    found = rows(data)
    assert (found["issue-app-8"]["state"], found["issue-app-8"]["asks"]) == ("needs_you", 1)
    assert found["issue-app-9"]["state"] == "stalled"
    [ask] = data["action_queue"]["asks"]
    assert (ask["ref"], ask["session"], ask["initiative_id"]) == ("session", LEAD, "issue-app-8")


@pytest.mark.parametrize(
    "items, marked",
    [("acme/app#50", {"issue-app-8"}), ("acme/app#8 acme/app#9", set()), ("", set())],
    ids=["one-initiative", "two", "none"],
)
def test_a_coordinators_ask_marks_the_one_initiative_it_is_linked_to(
    collect, items: str, marked: set
) -> None:
    data = collect(
        [session(PM, "PM", inherit__work_items=items)],
        [issue(8), issue(9)],
        [pr(50, "", 8), pr(51, "", 9)],
        cards={PM: [card(PM)]},
    )
    assert {i for i, r in rows(data).items() if r["state"] == "needs_you"} == marked
    [ask] = data["action_queue"]["asks"]  # listed either way
    assert ask["initiative_id"] == next(iter(marked), None)


HUB = "https://github.com/acme/"


def asking(sid: str, question: str = "Which one?", ref: str = "") -> dict:
    made = card(sid)
    made["params"]["ask_user_question"]["questions"][0]["question"] = question
    if ref:
        made["params"]["ask_user_question"]["ask"] = {"kind": "decision", "blocked_ref": ref}
    return made


def marked(data: dict) -> set[str]:
    """The rows that need the owner, which the one ask's own row must agree with."""
    found = {i for i, r in rows(data).items() if r["state"] == "needs_you"}
    [ask] = data["action_queue"]["asks"]
    assert ask["initiative_id"] == next(iter(found), None) and "links" not in ask
    return found


def two_initiatives(collect, sessions: list, asked: dict) -> dict:
    """Epic 1 with story 2, its PR 50 and its merged PR 40; issue 9 with PR 51; issue 7, on which nobody works."""
    epic = issue(
        1,
        labels=nodes({"name": "epic"}),
        subIssuesSummary={"total": 1, "completed": 0},
        subIssues=nodes(in_repo(2, closedAt=None)),
    )
    issues = [epic, issue(2, parent=in_repo(1)), issue(7), issue(9)]
    [(sid, made)] = asked.items()
    return collect(
        sessions,
        issues,
        [pr(50, "", 2), pr(51, "", 9)],
        merged=[pr(40, "Part of #2", mergedAt=at(20)), pr(41, "", mergedAt=at(20))],
        cards={sid: [made]},
    )


@pytest.mark.parametrize(
    "ref, row",
    [
        ("acme/app#1", {"epic-app-1"}),
        ("acme/app#2", {"epic-app-1"}),
        ("acme/app#50", {"epic-app-1"}),
        ("acme/app#40", {"epic-app-1"}),  # merged
        ("acme/app#7", set()),  # in no row: never the manager's claim instead
    ],
)
def test_a_managers_card_marks_the_initiative_it_names(collect, ref: str, row: set) -> None:
    """Whatever the manager claims and its question links."""
    pm = session(PM, "PM", inherit__work_items="acme/app#9")
    data = two_initiatives(collect, [pm], {PM: asking(PM, f"See {HUB}app/issues/9", ref)})
    assert marked(data) == row


@pytest.mark.parametrize(
    "links, row",
    [
        (["app/issues/1"], {"epic-app-1"}),
        (["app/issues/2", "app/pull/50/files", "app/pull/40"], {"epic-app-1"}),
        (["app/pull/51#issuecomment-3"], {"issue-app-9"}),
        (["app/issues/1", "app/issues/9"], set()),
        (["app/issues/1", "app/issues/7"], set()),
        (["app/issues/1", "app/pull/41"], set()),
        (["app/issues/1", "untracked/issues/1"], set()),
        (["app/issues/7"], set()),
        ([], set()),
    ],
    ids=["epic", "all-of-one", "pr", "two", "one-in-no-row", "stray-pr", "untracked", "none", "no"],
)
def test_a_managers_card_that_names_nothing_marks_the_one_initiative_it_links(
    collect, links: list, row: set
) -> None:
    question = " ".join(["Go?", "x" * 300, *(f"[it]({HUB}{x})" for x in links)])
    data = two_initiatives(collect, [session(PM, "PM")], {PM: asking(PM, question)})
    assert marked(data) == row


def test_a_managers_links_outrank_its_own_claims(collect) -> None:
    pm = session(PM, "PM", inherit__work_items="acme/app#9")
    for links, row in (("app/issues/1", {"epic-app-1"}), ("app/issues/7", set())):
        data = two_initiatives(collect, [pm], {PM: asking(PM, f"Go? {HUB}{links}")})
        assert marked(data) == row


def test_a_link_moves_a_chats_card_but_not_a_builders(collect) -> None:
    question = f"Go? {HUB}app/issues/1"
    chat = session(LEAD, "Notes", omni__role="direct")
    assert marked(two_initiatives(collect, [chat], {LEAD: asking(LEAD, question)})) == {
        "epic-app-1"
    }
    builder = session(LEAD, "Lead", omni__role="lead", inherit__work_items="acme/app#9")
    assert marked(two_initiatives(collect, [builder], {LEAD: asking(LEAD, question)})) == {
        "issue-app-9"
    }
    both = f"{question} {HUB}app/issues/9"
    assert marked(two_initiatives(collect, [chat], {LEAD: asking(LEAD, both)})) == {
        f"sess-{LEAD[:12]}"
    }


def test_a_builders_card_on_an_item_in_no_row_stays_with_the_builder(collect) -> None:
    builder = session(LEAD, "Lead", omni__role="lead", inherit__work_items="acme/app#9")
    data = two_initiatives(collect, [builder], {LEAD: asking(LEAD, ref="acme/app#77")})
    assert marked(data) == {"issue-app-9"}
