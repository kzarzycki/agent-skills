"""Open PRs with a non-merge commit in the last 24h are Moving, not Stalled (#5418)."""

from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
NOW = 1_700_000_000.0
HOUR = 3600
DAY = 86400
OLD = "2023-09-01T00:00:00Z"  # long before any moving window


def iso(offset_seconds: float) -> str:
    return (
        dt.datetime.fromtimestamp(NOW + offset_seconds, tz=dt.UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


@pytest.fixture
def factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import cos_values
    import factory as module

    monkeypatch.delenv("RUNNER_SERVER_URL", raising=False)
    (tmp_path / "cos.yml").write_text(
        "server: https://a.invalid\ndashboard:\n  repos: {org/app: app, org/lib: library}\n"
    )
    module.configure(cos_values.load(home=tmp_path))
    return module


def nodes(*items: dict, has_prev: bool = False, start_cursor: str | None = None) -> dict:
    return {
        "nodes": list(items),
        "pageInfo": {
            "hasNextPage": False,
            "endCursor": None,
            "hasPreviousPage": has_prev,
            "startCursor": start_cursor,
        },
    }


def commit(
    authored: str,
    committed: str | None = None,
    parents: int = 1,
) -> dict:
    return {
        "commit": {
            "authoredDate": authored,
            "committedDate": committed or authored,
            "parents": {"totalCount": parents},
        }
    }


def linked(n: int, repo: str = "org/app", **k: object) -> dict:
    return {"number": n, "repository": {"nameWithOwner": repo}, **k}


def pr(
    n: int,
    *,
    closes: tuple[int, ...] = (),
    commits: tuple[dict, ...] = (),
    base: str = "main",
    updated: str = OLD,
    labels: tuple[str, ...] = (),
    has_prev: bool = False,
    start_cursor: str | None = None,
    **k: object,
) -> dict:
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
        "updatedAt": updated,
        "labels": nodes(*({"name": name} for name in labels)),
        "comments": nodes(),
        "closingIssuesReferences": nodes(*(linked(i) for i in closes)),
        "recentCommits": nodes(*commits, has_prev=has_prev, start_cursor=start_cursor),
        **k,
    }


def issue(
    n: int,
    *,
    labels: tuple[str, ...] = (),
    blocked: tuple[int, ...] = (),
    **k: object,
) -> dict:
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
        "blockedBy": nodes(*(linked(b, state="OPEN") for b in blocked)),
        **k,
    }


def epic(n: int, *stories: int, completed: int = 0, **k: object) -> dict:
    below = nodes(*(linked(s, closedAt=None) for s in stories))
    total = {"total": len(stories), "completed": completed}
    return issue(n, labels=("epic",), subIssues=below, subIssuesSummary=total, **k)


def run_work(
    factory,
    prs: tuple[dict, ...] = (),
    issues: tuple[dict, ...] = (),
    asks: list[dict] | None = None,
    manifest: list[dict] | None = None,
) -> dict:
    found = {"open": nodes(*prs), "issues": nodes(*issues), "merged": nodes(), "refs": nodes()}
    repos = [factory.shape_repo("org/app", found, {}, NOW)]
    return factory.partition_work(list(manifest or []), repos, [], list(asks or []), NOW)[0]


def rows_by_id(w: dict) -> dict[str, dict]:
    all_rows = [*w["main"], *w["parked"], *(r for g in w["other_work"] for r in g["rows"])]
    return {r["id"]: r for r in all_rows}


# ---- core 24h non-merge commit rule ----------------------------------------------------------------------------


def test_open_pr_with_recent_non_merge_commit_is_moving_and_updates_last_progress_at(
    factory,
) -> None:
    recent = iso(-6 * HOUR)
    w = run_work(
        factory,
        prs=(
            pr(1, commits=(commit(recent),)),
            pr(2, closes=(10,), commits=(commit(recent),)),
            pr(3, closes=(21,), commits=(commit(recent),)),
        ),
        issues=(issue(10), epic(20, 21), issue(21, parent={"number": 20})),
    )
    rows = rows_by_id(w)
    expected_ts = pytest.approx(NOW - 6 * HOUR, abs=1)
    for rid in ("pr-app-1", "issue-app-10", "epic-app-20"):
        assert rows[rid]["state"] == "moving"
        assert rows[rid]["last_progress_at"] == expected_ts


def test_non_merge_commit_past_24h_stays_stalled_even_inside_standalone_or_epic_window(
    factory,
) -> None:
    # 36h ago is past 24h, even though standalone window is 5d and epic window is 14d
    stale = iso(-36 * HOUR)
    w = run_work(
        factory,
        prs=(
            pr(1, commits=(commit(stale),)),
            pr(2, closes=(10,), commits=(commit(stale),)),
            pr(3, closes=(21,), commits=(commit(stale),)),
        ),
        issues=(issue(10), epic(20, 21), issue(21, parent={"number": 20})),
    )
    rows = rows_by_id(w)
    expected_ts = pytest.approx(NOW - 36 * HOUR, abs=1)
    for rid in ("pr-app-1", "issue-app-10", "epic-app-20"):
        assert rows[rid]["state"] == "stalled"
        assert rows[rid]["last_progress_at"] == expected_ts


def test_merge_commit_within_24h_does_not_count(factory) -> None:
    recent = iso(-2 * HOUR)
    w = run_work(
        factory,
        prs=(
            pr(1, commits=(commit(recent, parents=2),)),
            pr(2, commits=(commit(recent, parents=3),)),  # octopus merge
        ),
    )
    rows = rows_by_id(w)
    assert rows["pr-app-1"]["state"] == "stalled"
    assert rows["pr-app-1"]["last_progress_at"] is None
    assert rows["pr-app-2"]["state"] == "stalled"
    assert rows["pr-app-2"]["last_progress_at"] is None


def test_merge_commit_followed_by_older_non_merge_commit_within_24h_is_moving(factory) -> None:
    coding = iso(-18 * HOUR)
    merge_base = iso(-1 * HOUR)
    w = run_work(
        factory,
        prs=(pr(1, commits=(commit(coding, parents=1), commit(merge_base, parents=2))),),
    )
    row = rows_by_id(w)["pr-app-1"]
    assert row["state"] == "moving"
    assert row["last_progress_at"] == pytest.approx(NOW - 18 * HOUR, abs=1)


def test_rebased_old_commit_with_new_committer_date_stays_stalled(factory) -> None:
    old_author = iso(-4 * DAY)
    new_committer = iso(-1 * HOUR)
    w = run_work(
        factory,
        prs=(pr(1, commits=(commit(old_author, committed=new_committer, parents=1),)),),
    )
    row = rows_by_id(w)["pr-app-1"]
    assert row["state"] == "stalled"
    assert row["last_progress_at"] == pytest.approx(NOW - 4 * DAY, abs=1)


def test_future_authored_commit_cannot_spoof_freshness(factory) -> None:
    spoofed_author = iso(-1 * HOUR)
    old_committer = iso(-3 * DAY)
    w = run_work(
        factory,
        prs=(pr(1, commits=(commit(spoofed_author, committed=old_committer, parents=1),)),),
    )
    row = rows_by_id(w)["pr-app-1"]
    assert row["state"] == "stalled"
    assert row["last_progress_at"] == pytest.approx(NOW - 3 * DAY, abs=1)


def test_updated_at_from_comments_or_labels_never_makes_row_moving(factory) -> None:
    w = run_work(
        factory,
        prs=(pr(1, updated=iso(-1 * HOUR), commits=()),),
    )
    row = rows_by_id(w)["pr-app-1"]
    assert row["state"] == "stalled"
    assert row["last_progress_at"] is None


# ---- precedence & recency sort ---------------------------------------------------------------------------------


def test_precedence_needs_you_parked_and_all_stories_done_beat_moving(factory) -> None:
    recent = iso(-2 * HOUR)
    asks = [
        {
            "id": "ask-1",
            "ref": "org/app#10",
            "links": [],
            "session": None,
            "urgency": "normal",
            "created_at": NOW - HOUR,
        }
    ]
    w = run_work(
        factory,
        prs=(
            pr(1, closes=(10,), commits=(commit(recent),)),
            pr(2, closes=(11,), commits=(commit(recent),)),
            pr(3, closes=(12,), commits=(commit(recent),)),
            pr(4, base="b1", closes=(13,), commits=(commit(recent),)),
        ),
        issues=(
            issue(10),
            issue(11, labels=("loop:hold",)),
            issue(12),
            issue(13, blocked=(99,)),
            epic(30, 31, completed=1),
        ),
        asks=asks,
        manifest=[
            {"id": "paused-m", "title": "Paused", "issues": ["org/app#12"], "paused": "on hold"}
        ],
    )
    rows = rows_by_id(w)
    assert rows["issue-app-10"]["state"] == "needs_you"
    assert rows["issue-app-11"]["state"] == "parked"
    assert rows["paused-m"]["state"] == "parked"
    assert rows["epic-app-30"]["state"] == "all_stories_done"
    # Moving (recent non-merge commit) beats waiting (stacked/blocked)
    assert rows["issue-app-13"]["state"] == "moving"


def test_recency_uses_latest_non_merge_commit_timestamp(factory) -> None:
    older = iso(-10 * HOUR)
    newer = iso(-2 * HOUR)
    w = run_work(
        factory,
        prs=(
            pr(1, closes=(10,), commits=(commit(older),)),
            pr(2, closes=(11,), commits=(commit(newer),)),
        ),
        issues=(issue(10), issue(11)),
    )
    # In default order, moving rows sort newest progress first
    assert [r["id"] for r in w["main"]] == ["issue-app-11", "issue-app-10"]
    assert w["main"][0]["last_progress_at"] == pytest.approx(NOW - 2 * HOUR, abs=1)
    assert w["main"][1]["last_progress_at"] == pytest.approx(NOW - 10 * HOUR, abs=1)


# ---- backfill reading past merges & end-to-end paginated GraphQL queries ---------------------------------------


def test_gh_repo_reads_further_back_when_tail_is_all_merges_within_24h(
    factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    merges = tuple(commit(iso(-h * HOUR), parents=2) for h in range(10, 0, -1))
    earlier_coding = commit(iso(-15 * HOUR), parents=1)
    pr_node = pr(42, commits=merges, has_prev=True, start_cursor="cur-1")
    queries_seen: list[tuple[str, dict[str, str]]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        args = dict(a.split("=", 1) for a in cmd[4::2])
        q = args["query"]
        queries_seen.append((q, args))
        if q == factory.GQL_ISSUES:
            data = {"tracked": nodes(), "held": nodes(), "repository": {"issues": nodes()}}
        elif q == factory.GQL_OPEN_PRS:
            data = {"repository": {"open": nodes(pr_node)}}
        elif q == factory.GQL_PR_COMMITS:
            assert args["pr"] == "42"
            assert args["before"] == "cur-1"
            data = {
                "repository": {"pullRequest": {"commits": nodes(earlier_coding, has_prev=False)}}
            }
        else:
            data = {"repository": {"done": nodes(), "merged": nodes(), "refs": nodes()}}
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"data": data}), stderr="")

    monkeypatch.setattr(factory.subprocess, "run", fake_run)
    raw = factory.gh_repo("org/app", now=NOW)
    assert sum(1 for q, _ in queries_seen if q == factory.GQL_PR_COMMITS) == 1

    shaped = factory.shape_repo("org/app", raw, {}, NOW)
    w = factory.partition_work([], [shaped], [], [], NOW)[0]
    row = rows_by_id(w)["pr-app-42"]
    assert row["state"] == "moving"
    assert row["last_progress_at"] == pytest.approx(NOW - 15 * HOUR, abs=1)


def test_gh_repo_skips_backfill_when_oldest_fetched_merge_already_past_24h(
    factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Oldest merge in the fetched page is 36h old -> a <24h non-merge commit before it is ruled out
    merges = (commit(iso(-36 * HOUR), parents=2), commit(iso(-2 * HOUR), parents=2))
    pr_node = pr(43, commits=merges, has_prev=True, start_cursor="cur-old")
    backfill_calls = 0

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        nonlocal backfill_calls
        args = dict(a.split("=", 1) for a in cmd[4::2])
        q = args["query"]
        if q == factory.GQL_PR_COMMITS:
            backfill_calls += 1
        if q == factory.GQL_ISSUES:
            data = {"tracked": nodes(), "held": nodes(), "repository": {"issues": nodes()}}
        elif q == factory.GQL_OPEN_PRS:
            data = {"repository": {"open": nodes(pr_node)}}
        else:
            data = {"repository": {"done": nodes(), "merged": nodes(), "refs": nodes()}}
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"data": data}), stderr="")

    monkeypatch.setattr(factory.subprocess, "run", fake_run)
    raw = factory.gh_repo("org/app", now=NOW)
    assert backfill_calls == 0

    shaped = factory.shape_repo("org/app", raw, {}, NOW)
    w = factory.partition_work([], [shaped], [], [], NOW)[0]
    assert rows_by_id(w)["pr-app-43"]["state"] == "stalled"


def test_collect_end_to_end_keeps_errors_empty_with_commit_fields(
    factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    recent = iso(-3 * HOUR)
    pages = {
        "issues": [nodes(issue(10))],
        "open": [
            nodes(pr(1, closes=(10,), commits=(commit(recent),))),
            nodes(pr(2, commits=(commit(recent, parents=2),))),
        ],
    }

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        args = dict(a.split("=", 1) for a in cmd[4::2])
        q, at = args["query"], int(args.get("cursor", 0))
        key = {factory.GQL_ISSUES: "issues", factory.GQL_OPEN_PRS: "open"}.get(q)
        data = {"tracked": nodes(), "held": nodes(), "repository": {}}
        if key is None:
            data["repository"] = {"done": nodes(), "merged": nodes(), "refs": nodes()}
        elif args["n"] == "app":
            asked = set(re.findall(r"\w+", q))
            found = [{k: v for k, v in n.items() if k in asked} for n in pages[key][at]["nodes"]]
            more = {"hasNextPage": at + 1 < len(pages[key]), "endCursor": str(at + 1)}
            data["repository"] = {key: {"nodes": found, "pageInfo": more}}
        else:
            data["repository"] = {key: nodes()}
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"data": data}), stderr="")

    class Og:
        def call(self, method: str, path: str) -> dict:
            return {"data": [], "hosts": [], "scheduled_tasks": []}

    monkeypatch.setattr(factory.subprocess, "run", fake_run)
    monkeypatch.setattr(factory, "limits", lambda *a: {})
    monkeypatch.setattr(factory, "spend", lambda: None)
    monkeypatch.setattr(factory.factory_asks, "store", lambda home: factory.factory_asks.CARDS)
    snap = factory.collect(Og(), lambda e: "", {}, NOW)

    assert snap["errors"] == {}
    rows = rows_by_id(snap["work"])
    assert rows["issue-app-10"]["state"] == "moving"
    assert rows["issue-app-10"]["last_progress_at"] == pytest.approx(NOW - 3 * HOUR, abs=1)
    assert rows["pr-app-2"]["state"] == "stalled"
    assert "recentCommits: commits(last:" in factory.GQL_OPEN_PRS
    assert "authoredDate committedDate parents{totalCount}" in factory.GQL_OPEN_PRS
