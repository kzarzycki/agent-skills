"""A PR the merge queue dequeues reaches the lead that owns it, and the queue's rejections are counted (#2085).

The seam: ``gh`` faked to serve repo o/r's open PRs (none), its issue comments (Mergify's status comments, one per queue
entry) and each failing job's log; the Omnigent server faked as a fleet of sessions with labels, parents and an
archived flag, so the supervisor's PR poll reads and routes them as it would GitHub's and Omnigent's."""

import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import unquote

import pytest
from test_omnigent_agent import Leads, ending, omnigent_agent, supervised, told

DAY = 86400.0
FIXTURE = Path(__file__).with_name(
    "mergify_queue_comments.json"
)  # copied from a real PR's Mergify comments


def iso(ago: float) -> str:
    return datetime.fromtimestamp(time.time() - ago, UTC).isoformat()


def comment(
    cid: int,
    pr: int,
    state: str = "dequeued",
    code: str = "CHECKS_FAILED",
    jobs: tuple[int, ...] = (),
    ago: float = 60.0,
    fault: bool = False,
    login: str = "mergify[bot]",
    head: str = "",
    queued_ago: float = 0.0,
) -> dict:
    """A Mergify status comment shaped as the real one: its payload, then a ``Failing checks:`` list of ``qualify``
    runs, one per job in ``jobs``."""
    payload = {"version": 1, "state": state, "left_at": iso(ago)}
    if queued_ago:
        payload["queued_at"] = iso(queued_ago)
    if state == "dequeued":
        payload["dequeue_reason"] = {"code": code, "checks": ["qualify"] * bool(jobs)}
    url = "https://github.com/o/r/actions/runs/9/job/{}"
    failing = "".join(
        f"- ❌ [`qualify`]({url.format(j)}) ([job log]({url.format(j)}))\n" for j in jobs
    )
    body = (
        "<!---\nDO NOT EDIT\n-*- Mergify Payload -*-\n"
        + json.dumps(payload)
        + "\n-*- Mergify Payload End -*-\n-->\n\n### Left the queue\n\n"
        + (f"- 🚫 **Left the queue** 23:47 · `{head}`\n\n" if head else "")
        # an earlier attempt's red run, in the history above the reason: not one of the failing checks
        + f"- ❌ **Checks failed (attempt 1/2)**\n  - ❌ [`old`]({url.format(1)})\n\n"
        + ("**The failure is in this pull request.** It failed alone on top of `main`.\n\n" * fault)
        + (f"Failing checks:\n{failing}\n**To get back in the queue**\n" if jobs else "")
    )
    return {
        "id": cid,
        "issue_url": f"https://api.github.com/repos/o/r/issues/{pr}",
        "user": {"login": login},
        "updated_at": iso(ago - 1),
        "body": body,
    }


def log_of(*tests: str) -> str:
    stamp = "2026-11-22T23:46:42.6823503Z"
    return (
        "".join(f"{stamp} FAILED {t} - AssertionError: x\n" for t in tests) + f"{stamp} 1 failed\n"
    )


class GitHub:
    """``gh`` for repo o/r: ``comments`` is its issue comments (a test adds to it between polls), ``logs`` each job's
    log; ``down`` makes the next reads fail (``RateLimited`` when it is ``"limit"``). Each call is recorded."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.comments: list[dict] = []
        self.logs: dict[int, str] = {}
        self.pr_comments: dict[
            int, list[dict]
        ] = {}  # a PR's own comments, where its Owner record sits (#2496)
        self.calls: list[tuple[str, ...]] = []
        self.pulls: list[
            dict
        ] = []  # open PRs the poll lists (a head to say the PR was pushed since)
        self.down = ""
        self.pulls_down = False
        self.pull: dict[int, dict] = {}  # a PR's own read, by number
        self.states: dict[int, str] = {}  # a PR's state (default open), by number
        self.log_limit = 0  # the next log reads refused for the rate limit
        monkeypatch.setattr(omnigent_agent, "gh", self.gh)

    def gh(self, *args: str, timeout: float = 0) -> str:
        self.calls.append(args)
        path = next((a for a in args if a.startswith("repos/")), "")
        if self.down == "limit" and "comments" in path:
            raise omnigent_agent.RateLimited("gh api: API rate limit exceeded", 0.0)
        if self.down and "comments" in path:
            raise omnigent_agent.Fail("gh api: HTTP 502")
        if self.pulls_down and "pulls" in path:
            raise omnigent_agent.Fail("gh api: HTTP 502")
        if job := re.fullmatch(r"repos/o/r/actions/jobs/(\d+)/logs", path):
            if self.log_limit:
                self.log_limit -= 1
                raise omnigent_agent.RateLimited("gh api: API rate limit exceeded", 0.0)
            return self.logs.get(int(job[1]), "no tests ran\n")
        if own := re.fullmatch(r"repos/o/r/issues/(\d+)/comments\?.*", path):
            rows = self.pr_comments.get(int(own[1]), [])
            out = json.dumps(rows if "page=1" in path else [])
        elif row := re.fullmatch(
            r"repos/o/r/issues/(\d+)", path
        ):  # the issue row: whether the PR is open (#4263)
            out = json.dumps({"number": int(row[1]), "state": self.states.get(int(row[1]), "open")})
        elif (one := re.fullmatch(r"repos/o/r/pulls/(\d+)", path)) and int(one[1]) in self.pull:
            out = json.dumps(self.pull[int(one[1])])
        elif path.startswith("repos/o/r/pulls?"):
            out = json.dumps(self.pulls if "page=1" in path else [])
        elif path.startswith("repos/o/r/issues/comments?"):
            since = unquote(re.search(r"since=([^&]+)", path)[1])
            shown = [c for c in self.comments if c["updated_at"] >= since]
            out = json.dumps(shown if "page=1" in path else [])
        else:
            raise omnigent_agent.Fail(f"gh {' '.join(args)}: HTTP 404")
        return f'HTTP/2.0 200 OK\nEtag: "{hash(out)}"\n\n{out}'

    def listings(self) -> list[str]:
        return [a for c in self.calls for a in c if "issues/comments" in a]

    def log_reads(self) -> list[str]:
        return [a for c in self.calls for a in c if a.endswith("/logs")]


class Fleet(Leads):
    """Followed lead ``a`` (its labels in ``snaps``) and any other sessions, listed with their labels, parents and
    archived flag, as ``GET /v1/sessions`` lists them; an archived session takes no message until unarchived.
    ``refuse_unarchive`` makes the unarchive fail."""

    def __init__(self, **histories: list[dict]) -> None:
        super().__init__(**histories)
        self.unarchived: list[str] = []
        self.refuse_unarchive = False
        self.unlisted = 0  # the next session lists that fail

    def call(self, method: str, path: str, body: object = None) -> dict:
        assert method == "GET" and path.startswith("/v1/sessions?"), path
        if self.unlisted:
            self.unlisted -= 1
            raise omnigent_agent.Fail("GET /v1/sessions: HTTP 502")
        rows = [{"id": s, **self.snaps.get(s, {})} for s in self.histories]
        return {"data": rows}

    def unarchive(self, sid: str) -> None:
        if self.refuse_unarchive:
            raise omnigent_agent.Fail(f"PATCH /v1/sessions/{sid}: HTTP 503")
        self.unarchived.append(sid)
        self.snaps[sid].pop("archived", None)


def fleet(tmp_path: Path, **sessions: dict) -> tuple[Path, Fleet]:
    """Lead ``a`` followed in the registry, quiet on a named wait; each of ``sessions`` another session with the
    given info (labels, ``parent_session_id``, ``archived``)."""
    registry = tmp_path / "registry"
    registry.write_text(f"a={tmp_path / 'a.md'}\t{tmp_path / 'a.md.brief'}\tfollow\n")
    quiet = [told("brief", 9000), ending("STILL WORKING: waiting on CI\nWaits: CI", 8000)]
    og = Fleet(a=list(quiet), **{s: list(quiet) for s in sessions})
    og.snaps.update(sessions)
    return registry, og


def run(
    og: Fleet, registry: Path, monkeypatch: pytest.MonkeyPatch, polls: int, between=lambda p: None
) -> None:
    monkeypatch.setattr(omnigent_agent, "PR_STALL_POLL", 0.0)
    monkeypatch.setattr(omnigent_agent, "HEAD_SECONDS", 1e9)
    supervised(
        og, registry, monkeypatch, polls, between, notify="cos", console=True, stall_repos=("o/r",)
    )


def relays(og: Fleet, pr: int) -> list[tuple[str, str]]:
    return [(s, t) for s, t in og.inbox if f"o/r#{pr} left the merge queue" in t]


def acts(og: Fleet, word: str) -> list[str]:
    return [t for s, t in og.inbox if s == "cos" and word in t and "[act]" in t]


def test_queue_comment_parses() -> None:
    """The real comments: a dequeue (its last run's failing check, not the earlier attempts' runs above it, and
    Mergify's fault line) and a merge; a comment without the payload, or not from Mergify, is no entry."""
    dequeue, merged = json.loads(FIXTURE.read_text())
    entry = omnigent_agent.queue_comment(dequeue)
    assert entry is not None
    assert (entry["pr"], entry["state"], entry["code"]) == (1874, "dequeued", "CHECKS_FAILED")
    assert entry["checks"] == [
        [
            "qualify",
            "https://github.com/kzarzycki/agent-skills/actions/runs/45084791976/job/137400839102",
            "137400839102",
        ]
    ]
    assert entry["fault"].startswith("The failure is in this pull request.")
    assert entry["left_at"] == pytest.approx(
        datetime.fromisoformat("2026-11-22T23:47:29.822708+00:00").timestamp()
    )
    done = omnigent_agent.queue_comment(merged)
    assert done is not None
    assert (done["pr"], done["state"], done["code"], done["checks"], done["fault"]) == (
        1874,
        "merged",
        "",
        [],
        "",
    )
    assert omnigent_agent.queue_comment({**dequeue, "user": {"login": "someone"}}) is None
    plain = {**dequeue, "body": "Queue requested — the merge queue status continues below."}
    assert omnigent_agent.queue_comment(plain) is None


def test_failed_tests_strip_the_actions_timestamp() -> None:
    log = log_of("tests/test_a.py::test_x[p-1]", "tests/test_b.py::test_y") + log_of(
        "tests/test_a.py::test_x[p-1]"
    )
    assert omnigent_agent.failed_tests(log) == [
        "tests/test_a.py::test_x[p-1]",
        "tests/test_b.py::test_y",
    ]


def test_own_pr_adds_to_the_label_list_and_every_reader_takes_it() -> None:
    """`own-pr` appends once; the readers of the label (the PR list, the reap hold, the twin check) take the list."""
    labelled = {"omni.pr": "o/r#12"}

    class Og:
        def info(self, sid):
            return {"labels": dict(labelled)}

        def label(self, sid, labels):
            labelled.update(labels)

    assert omnigent_agent.own_pr(Og(), "a", ["o/r#13", "o/r#14"]) == "a: owns o/r#13, o/r#14"
    assert labelled["omni.pr"] == "o/r#12,o/r#13,o/r#14"  # two refs, one write: none lost
    assert omnigent_agent.own_pr(Og(), "a", ["o/r#13"]) == "a: already owns o/r#13"
    assert labelled["omni.pr"] == "o/r#12,o/r#13,o/r#14"
    assert omnigent_agent.pr_labels(labelled["omni.pr"]) == [("o/r", 12), ("o/r", 13), ("o/r", 14)]
    with pytest.raises(omnigent_agent.Fail):
        omnigent_agent.own_pr(Og(), "a", ["13"])


def owner_comment(session: str) -> dict:
    """The record gatekeeper's `check build` leaves on a PR: `Owner: <the lead's session link>`, one line."""
    body = f"Owner: https://x.test/c/{session}\n"
    return {"id": 1, "body": body, "user": {"login": "ci-account"}}


def test_owner_record_reads_the_session_in_the_last_record() -> None:
    assert omnigent_agent.owner_record([owner_comment("s1")]) == "s1"
    assert omnigent_agent.owner_record([owner_comment("s1"), owner_comment("s2")]) == "s2"
    assert (
        omnigent_agent.owner_record([{"body": "Assigned: @x"}, {"body": "Owner: elsewhere\n"}])
        == ""
    )
    assert omnigent_agent.owner_record([{"body": "no record"}]) is None


def queue(*entries: tuple[int, int, str, tuple[str, ...]], ago: float = 3600) -> dict:
    """A ``queue_read`` memo of entries ``(id, pr, state, tests)``, each ``ago`` seconds old."""
    return {
        "since": iso(0),
        "entries": {
            str(cid): {
                "pr": pr,
                "state": state,
                "left_at": time.time() - ago,
                "code": "CHECKS_FAILED" if state == "dequeued" else "",
                "checks": [["qualify", "u", "1"]] if state == "dequeued" else [],
                "fault": "",
                "tests": list(tests),
                "told": True,
            }
            for cid, pr, state, tests in entries
        },
    }


def kinds(said: list[tuple[str, str, str]]) -> list[str]:
    return [k for _, k, _ in said]


def test_rejection_share_threshold() -> None:
    merged = [(i, i, "merged", ()) for i in range(1, 5)]
    memo = queue(*merged, (10, 10, "dequeued", ("t::a",)), (11, 11, "dequeued", ("t::b",)))
    [(_, kind, line)] = omnigent_agent.queue_alarms("o/r", memo)
    assert kind == "queue-rejects"
    assert (
        "rejected 2 of 6 entries" in line
        and "33%" in line
        and "#10 (t::a)" in line
        and "#11 (t::b)" in line
    )
    assert omnigent_agent.queue_alarms("o/r", memo) == []  # the next poll: none
    for i in range(20, 25):  # 2 of 11: back under 20%, which re-arms it
        memo["entries"][str(i)] = {**memo["entries"]["1"], "pr": i}
    assert omnigent_agent.queue_alarms("o/r", memo) == []
    memo["entries"]["30"] = {**memo["entries"]["10"], "pr": 30, "tests": ["t::c"]}  # 3 of 12: 25%
    assert kinds(omnigent_agent.queue_alarms("o/r", memo)) == ["queue-rejects"]
    few = queue(
        (1, 1, "merged", ()),
        (2, 2, "merged", ()),
        (3, 3, "dequeued", ("t::a",)),
        (4, 4, "dequeued", ("t::b",)),
    )
    assert omnigent_agent.queue_alarms("o/r", few) == []  # 4 entries: under the floor


def test_a_dequeue_other_than_failed_checks_is_an_entry_not_a_rejection() -> None:
    memo = queue(
        *[(i, i, "merged", ()) for i in range(1, 4)], (8, 8, "dequeued", ()), (9, 9, "dequeued", ())
    )
    for e in memo["entries"].values():
        if e["state"] == "dequeued":
            e["code"] = "PR_MANUALLY_UNQUEUED"
    counts = omnigent_agent.queue_counts(memo["entries"])
    assert (counts["entries"], counts["rejected"]) == (5, [])


def test_two_prs_make_a_flake_and_one_does_not() -> None:
    two = queue((1, 1, "dequeued", ("t::a",)), (2, 2, "dequeued", ("t::a",)))
    assert omnigent_agent.queue_counts(two["entries"])["flakes"] == {"t::a": [1, 2]}
    one = queue((1, 1, "dequeued", ("t::a",)), (2, 1, "dequeued", ("t::a",)))  # the same PR twice
    assert omnigent_agent.queue_counts(one["entries"])["flakes"] == {}


def test_window_prunes(monkeypatch) -> None:
    gh = GitHub(monkeypatch)
    gh.comments += [
        comment(100, 12, jobs=(7,), ago=6 * DAY),
        comment(101, 13, state="merged", ago=60),
    ]
    memo: dict = {}
    omnigent_agent.queue_read("o/r", memo)
    assert sorted(memo["entries"]) == ["100", "101"]
    assert omnigent_agent.queue_counts(memo["entries"])["entries"] == 2
    later = time.time() + 2 * DAY  # #12's entry is now 8 days old
    assert omnigent_agent.queue_counts(memo["entries"], later)["entries"] == 1
    omnigent_agent.queue_read("o/r", memo, later)
    assert sorted(memo["entries"]) == ["101"]
    # the first read backfills 7 days and no more: an entry 8 days old is never kept
    gh.comments.append(comment(102, 14, ago=8 * DAY))
    gh.comments[-1]["updated_at"] = iso(10)  # edited since (a requeue line)
    omnigent_agent.queue_read("o/r", memo)
    assert "102" not in memo["entries"]


def test_the_first_read_counts_old_dequeues_and_relays_only_new_ones(monkeypatch) -> None:
    gh = GitHub(monkeypatch)
    gh.comments += [comment(100, 12, ago=2 * DAY), comment(101, 13, ago=60)]
    memo: dict = {}
    assert omnigent_agent.queue_read("o/r", memo) == ["101"]
    assert memo["entries"]["100"]["told"] is True
    since = gh.listings()[0]
    assert unquote(re.search(r"since=([^&]+)", since)[1]) <= iso(7 * DAY - 60)


def test_a_poll_where_nothing_moved_reads_the_same_path_for_a_304(monkeypatch) -> None:
    gh = GitHub(monkeypatch)
    gh.comments.append(comment(100, 12, ago=60))
    memo: dict = {}
    omnigent_agent.queue_read("o/r", memo)
    omnigent_agent.queue_read("o/r", memo)
    omnigent_agent.queue_read("o/r", memo)
    first, second, third = gh.listings()
    assert second == third  # the since cursor rests: the page's ETag answers it
    assert (
        unquote(re.search(r"since=([^&]+)", second)[1])
        == gh.comments[0]["updated_at"]
        != unquote(re.search(r"since=([^&]+)", first)[1])
    )
    assert any("If-None-Match" in a for a in gh.calls[-1])


def test_the_share_counts_at_its_boundaries() -> None:
    """5 entries is enough to judge; a share of exactly 20% is not over it."""
    merged = [(i, i, "merged", ()) for i in range(1, 4)]
    five = queue(*merged, (10, 10, "dequeued", ("t::a",)), (11, 11, "dequeued", ("t::b",)))
    assert kinds(omnigent_agent.queue_alarms("o/r", five)) == ["queue-rejects"]
    fifth = queue(*merged, (4, 4, "merged", ()), (10, 10, "dequeued", ("t::a",)))
    assert omnigent_agent.queue_alarms("o/r", fifth) == []


def test_falling_under_the_floor_does_not_re_arm_the_rejection_event() -> None:
    merged = [(i, i, "merged", ()) for i in range(1, 5)]
    memo = queue(*merged, (10, 10, "dequeued", ("t::a",)), (11, 11, "dequeued", ("t::b",)))
    assert kinds(omnigent_agent.queue_alarms("o/r", memo)) == ["queue-rejects"]
    kept = {c: memo["entries"].pop(c) for c in ("1", "2")}  # 2 of 4: over 20%, but under the floor
    assert omnigent_agent.queue_alarms("o/r", memo) == []
    memo["entries"].update(kept)  # 2 of 6 again: the share never dropped back, so no new event
    assert omnigent_agent.queue_alarms("o/r", memo) == []


def test_only_a_failed_checks_dequeue_reads_its_job_logs(monkeypatch) -> None:
    gh = GitHub(monkeypatch)
    gh.comments += [comment(100, 12, code="CONFLICT", jobs=(7,)), comment(101, 13, state="merged")]
    memo: dict = {}
    omnigent_agent.queue_read("o/r", memo)
    assert gh.log_reads() == [] and memo["entries"]["100"]["tests"] == []


def test_a_rate_limited_log_read_keeps_the_entry_for_the_next_read(monkeypatch) -> None:
    gh = GitHub(monkeypatch)
    gh.comments.append(comment(100, 12, jobs=(7,)))
    gh.logs[7] = log_of("t::a")
    gh.log_limit = 1
    memo: dict = {}
    with pytest.raises(omnigent_agent.RateLimited):
        omnigent_agent.queue_read("o/r", memo)
    assert "100" not in memo.get("entries", {}) and "since" not in memo
    assert omnigent_agent.queue_read("o/r", memo) == ["100"]
    assert memo["entries"]["100"]["tests"] == ["t::a"]


def test_a_failed_checks_dequeue_with_no_test_found_is_a_rejection() -> None:
    memo = queue((1, 1, "merged", ()), (2, 2, "dequeued", ()))
    assert omnigent_agent.queue_counts(memo["entries"])["rejected"] == ["2"]


def test_queue_comment_reads_queued_at_and_the_head() -> None:
    entry = omnigent_agent.queue_comment(comment(1, 12, jobs=(7,), head="1ae8cad", queued_ago=3600))
    assert entry["head"] == "1ae8cad"
    assert entry["queued_at"] == pytest.approx(time.time() - 3600, abs=5)
    assert omnigent_agent.queue_comment(comment(1, 12))["head"] == ""
