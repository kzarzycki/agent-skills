"""#4263: the supervisor's restart bootstrap, its heartbeat and its content-hash reload.

- bootstrap: a restart replays no `loop:dequeued` comment of a PR that is no longer open, re-seeds a lead's progress and
  idle clocks from its live history, and tells nothing of a worker that ended days before the run began;
- heartbeat: each poll writes `<registry>.heartbeat` atomically; `start --top-level --role lead.md` exits 2 on a
  missing or stale one and goes on with a fresh one;
- reload_outbox: a replaced script (by content, not only mtime) restarts the supervisor even with a line waiting to be
  posted, which is kept in the state file and delivered by the restarted run."""

import json
import os
import re
import sys
import time
from pathlib import Path

import pytest
from test_omnigent_agent import (
    COS,
    OTHER,
    FakeOmnigent,
    Fleet,
    Lead,
    Stop,
    aged,
    ending,
    fyis,
    manager,
    no_model,  # noqa: F401
    no_sleep,  # noqa: F401
    omnigent_agent,
    state_of,
    supervised,
    told,
)
from test_omnigent_queue_rejects import GitHub, comment, fleet, relays, run

CHECKS_HEARTBEAT = True  # conftest's default (no heartbeat check) is off for this module


class IssueGitHub(GitHub):
    """``GitHub`` that also answers the issue row of each PR in ``states`` (default open), as the supervisor's
    open-state check reads it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        super().__init__(monkeypatch)
        self.states: dict[int, str] = {}
        self.unreadable: dict[
            int, str
        ] = {}  # "missing": no state in the row; "down": the read fails

    def gh(self, *args: str, timeout: float = 0) -> str:
        path = next((a for a in args if a.startswith("repos/")), "")
        if one := re.fullmatch(r"repos/o/r/issues/(\d+)", path):
            self.calls.append(args)
            n = int(one[1])
            if self.unreadable.get(n) == "down":
                raise omnigent_agent.Fail("gh api: timed out")
            row = (
                {"number": n}
                if self.unreadable.get(n) == "missing"
                else {"number": n, "state": self.states.get(n, "open")}
            )
            out = json.dumps(row)
            return f'HTTP/2.0 200 OK\nEtag: "{hash(out)}"\n\n{out}'
        return super().gh(*args, timeout=timeout)

    def issue_reads(self) -> list[str]:
        return [a for c in self.calls for a in c if re.fullmatch(r"repos/o/r/issues/\d+", a)]


def labelled(og: Fleet, pr: int) -> None:
    og.snaps["a"] = {"labels": {"omni.pr": f"o/r#{pr}", "omni.role": "lead"}}


@pytest.mark.parametrize("state", ["closed", "open"])
def test_bootstrap_replays_no_dequeue_of_a_pr_that_is_no_longer_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    """Mergify's history holds a dequeue of #12 from a minute ago: the restart tells its lead only while #12 is open."""
    registry, og = fleet(tmp_path)
    labelled(og, 12)
    gh = IssueGitHub(monkeypatch)
    gh.states[12] = state
    gh.comments.append(comment(100, 12, code="CHECKS_FAILED", ago=60))
    run(og, registry, monkeypatch, 3)
    assert bool(relays(og, 12)) == (state == "open")
    assert not [t for s, t in og.inbox if "o/r#12 left the merge queue" in t and state == "closed"]


def test_bootstrap_reads_only_the_candidate_prs_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A merged PR's entry and a closed PR's dequeue: only the dequeue is a candidate, read once across polls."""
    registry, og = fleet(tmp_path)
    gh = IssueGitHub(monkeypatch)
    gh.states[13] = "closed"
    gh.comments += [comment(100, 12, state="merged", ago=60), comment(101, 13, ago=60)]
    run(og, registry, monkeypatch, 4)
    assert gh.issue_reads() == ["repos/o/r/issues/13"]
    assert not relays(og, 12) and not relays(og, 13)


@pytest.mark.parametrize("unreadable", ["missing", "down"])
def test_bootstrap_an_unread_open_state_defers_the_dequeue_until_it_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unreadable: str
) -> None:
    """The state is unknown (no state in the row, a failed read): the dequeue is neither told nor marked
    told, and the next sweep that reads it open tells it; one that reads it closed drops it."""
    registry, og = fleet(tmp_path)
    labelled(og, 12)
    gh = IssueGitHub(monkeypatch)
    gh.unreadable[12] = unreadable
    gh.comments.append(comment(100, 12, ago=60))
    monkeypatch.setattr(omnigent_agent, "PR_POLL_SECONDS", 0.0)

    def mend(poll: int) -> None:
        if poll == 2:
            assert not relays(og, 12)
            assert not any(
                e.get("told") for e in state_of(registry)["queue"]["o/r"]["entries"].values()
            )
            gh.unreadable.clear()

    run(og, registry, monkeypatch, 5, between=mend)
    assert relays(og, 12)


def test_bootstrap_a_reopened_pr_is_told_its_next_dequeue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Closed: its old dequeue is skipped. Reopened and dequeued again: the closed answer has expired, so it is told."""
    registry, og = fleet(tmp_path)
    labelled(og, 12)
    gh = IssueGitHub(monkeypatch)
    gh.states[12] = "closed"
    gh.comments.append(comment(100, 12, ago=60))
    monkeypatch.setattr(omnigent_agent, "PR_POLL_SECONDS", 0.0)

    def reopen(poll: int) -> None:
        if poll == 2:
            assert not relays(og, 12)
            gh.states[12] = "open"
            gh.comments.append(comment(101, 12, ago=1))

    run(og, registry, monkeypatch, 5, between=reopen)
    assert relays(og, 12)


def test_bootstrap_one_sweep_shares_one_read_of_a_pr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, og = fleet(tmp_path)
    gh = IssueGitHub(monkeypatch)
    gh.states[12] = "closed"
    gh.comments += [comment(100, 12, ago=60), comment(101, 12, ago=50)]
    run(og, registry, monkeypatch, 3)
    assert gh.issue_reads() == ["repos/o/r/issues/12"]


@pytest.mark.parametrize("cached_ago", [7 * 86400.0, 0.0])
def test_bootstrap_reseeds_progress_from_the_live_history_not_the_stale_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cached_ago: float
) -> None:
    """A state file a week old holds a lead's progress from then; the lead wrote an item ten minutes ago. The
    restarted supervisor takes the live time and raises no multi-hour 'no progress'."""
    registry = tmp_path / "registry"
    registry.write_text(f"a={tmp_path / 'a.md'}\t{tmp_path / 'a.md.brief'}\tfollow\n")
    recent = ending("STILL WORKING: building\nWaits: CI", 600)
    og = Lead(told("brief", 700000), recent)
    og.snap = {"status": "running"}
    kw = {"notify": "cos", "console": True, "fyi": "post"}
    supervised(og, registry, monkeypatch, 1, **kw)
    state = state_of(registry)
    state["leads"]["a"]["progress_at"] = time.time() - cached_ago
    registry.with_suffix(".state.json").write_text(json.dumps(state))
    supervised(og, registry, monkeypatch, 2, **kw)  # the restart
    assert state_of(registry)["leads"]["a"]["progress_at"] == pytest.approx(
        recent["created_at"], abs=1
    )
    assert not [p for p in fyis(og) if "no progress" in p]


@pytest.mark.parametrize("trailing", [False, True])
def test_bootstrap_seeds_a_followed_leads_idle_clock_from_its_last_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, trailing: bool
) -> None:
    """The idle clock of a lead that went idle an hour ago starts an hour back, not at the restart."""
    registry = tmp_path / "registry"
    registry.write_text(f"a={tmp_path / 'a.md'}\t{tmp_path / 'a.md.brief'}\tfollow\n")
    og = Lead(told("brief", 7200), ending("STILL WORKING: waiting", 3600))
    if trailing:  # a server event after the turn is no turn
        og.histories["a"].append(
            {"id": "ev", "type": "resource_event", "created_at": time.time() - 5}
        )
    og.snap = {"status": "idle"}
    seen: dict = {}
    real = omnigent_agent.follow

    def follow(rec, sid, idle_since, *a, **k):
        seen["idle_since"] = idle_since
        return real(rec, sid, idle_since, *a, **k)

    monkeypatch.setattr(omnigent_agent, "follow", follow)
    supervised(og, registry, monkeypatch, 1, notify="cos", console=True, fyi="post")
    held = seen["idle_since"]["a"][1]
    assert 3500 < time.monotonic() - held < 3700


def test_bootstrap_tells_nothing_of_a_worker_that_ended_days_before_the_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lead waits on a session that ended DONE three days ago: its end is history. One that ended minutes ago is
    news, as ever."""
    wait = f"STILL WORKING: waiting on {OTHER}. Report: m.md"
    news = {}
    for name, ago in (("old", 3 * 86400.0), ("new", 1300.0)):
        sub = tmp_path / name
        sub.mkdir()
        gone = {"status": "idle", "updated_at": time.time() - ago}
        registry, og = manager(sub, wait, m={"status": "idle"}, **{OTHER: gone})
        og.histories[OTHER] = [ending("DONE: all merged. Report: o.md", ago)]
        supervised(og, registry, monkeypatch, 2, notify=COS, console=True, fyi="post")
        news[name] = [t for s, t in og.inbox if "ended DONE" in t and OTHER in t]
    assert news["old"] == [] and news["new"]


@pytest.mark.parametrize("kind", ["done", "archived", "failed", "archived-unread", "failed-unread"])
def test_bootstrap_an_old_named_session_is_neither_quiet_nor_news(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """A three-day-old DONE, archived or failed session (the last two with no assistant turn) the lead's wait names
    is dropped from the deadline's quiet list and wakes nobody."""
    old = time.time() - 3 * 86400
    wait = f"STILL WORKING: waiting on {OTHER}. Report: m.md"
    snap = {"status": "idle", "updated_at": old}
    if kind.startswith("archived"):
        snap = {"status": "idle", "archived": True, "updated_at": old}
    elif kind.startswith("failed"):
        snap = {"status": "failed", "updated_at": old, "last_task_error": {"message": "boom"}}
    registry, og = manager(tmp_path, wait, m={"status": "idle"}, **{OTHER: snap})
    og.histories[OTHER] = (
        [ending("DONE: all merged. Report: o.md", 3 * 86400)] if kind == "done" else []
    )
    if kind.endswith("-unread"):  # its snapshot reads, its history times out

        def unreadable(sid: str) -> list[dict]:
            if sid == OTHER:
                raise omnigent_agent.Fail("HTTP 504: timed out")
            return Fleet.items(og, sid)

        monkeypatch.setattr(og, "items", unreadable)
    supervised(og, registry, monkeypatch, 2, notify=COS, console=True, fyi="post")
    posts = [t for s, t in og.inbox if s in ("m", COS)]
    assert not [
        t for t in posts if OTHER in t and ("ended" in t or "your wait" in t or "quiet" in t)
    ], posts


def beat(registry: Path, **fields: object) -> Path:
    path = omnigent_agent.heartbeat_path(registry)
    path.write_text(
        json.dumps(
            {
                "pid": os.getpid(),
                "written_at": time.time(),
                "script_sha256": "x",
                "poll_seconds": 5.0,
                "host": omnigent_agent.socket.gethostname(),
                **fields,
            }
        )
    )
    return path


def test_heartbeat_is_written_atomically_each_poll(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = tmp_path / "registry"
    registry.write_text(f"a={tmp_path / 'a.md'}\n")
    og = Fleet(a=[told("brief", 60)])
    real, renames, stamps = os.replace, [], []
    path = omnigent_agent.heartbeat_path(registry)

    def replace(src: Path, dst: Path) -> None:
        assert (
            Path(src).parent == Path(dst).parent
        )  # a rename in the same folder, never a partial file
        if Path(dst) == path:
            json.loads(Path(src).read_text())  # complete before it takes the name
            renames.append(dst)
        real(src, dst)

    monkeypatch.setattr(omnigent_agent.os, "replace", replace)
    supervised(
        og, registry, monkeypatch, 3, lambda poll: stamps.append(json.loads(path.read_text()))
    )
    assert len(renames) == 3  # one per poll
    written = json.loads(path.read_text())
    assert written["pid"] == os.getpid() and written["poll_seconds"] == omnigent_agent.POLL_SECONDS
    assert written["script_sha256"] == omnigent_agent.file_sha256(Path(omnigent_agent.__file__))
    assert abs(written["written_at"] - time.time()) < 60
    assert stamps[0]["written_at"] <= stamps[1]["written_at"]
    assert not list(tmp_path.glob("*.tmp"))


def lead_start(tmp_path: Path, registry: Path, *extra: str, role: str = "lead") -> list[str]:
    brief = tmp_path / "b.md"
    brief.write_text("do X")
    (tmp_path / f"{role}.md").write_text(f"You are a {role}.\n")
    return [
        "start", "claude", "t", str(brief), str(tmp_path / "a.md"),
        "--top-level", "--role", str(tmp_path / f"{role}.md"), "--registry", str(registry), *extra,
    ]  # fmt: skip


def started(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, registry: Path, *extra: str) -> int:
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: FakeOmnigent())
    monkeypatch.chdir(tmp_path)
    return omnigent_agent.main(lead_start(tmp_path, registry, *extra))


@pytest.mark.parametrize("problem", ["missing", "stale", "dead", "garbled"])
def test_heartbeat_start_top_level_lead_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    problem: str,
) -> None:
    registry = tmp_path / "leads.registry"
    path = omnigent_agent.heartbeat_path(registry)
    if problem == "stale":
        beat(registry, written_at=time.time() - 181)
    elif problem == "dead":
        beat(registry, pid=2**22 + 1234567)
    elif problem == "garbled":
        path.write_text("{")
    assert started(tmp_path, monkeypatch, registry) == 2
    err = capsys.readouterr().err
    assert str(path) in err
    assert any(why in err for why in ("no supervisor is polling", "not running", "unreadable"))
    assert "supervise --registry" in err and "--no-heartbeat-check" in err  # the remedy
    assert not registry.exists()  # nothing was started or armed


def test_heartbeat_start_top_level_lead_goes_on_with_a_fresh_beat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = tmp_path / "leads.registry"
    beat(registry)
    assert started(tmp_path, monkeypatch, registry) == 0


def test_heartbeat_a_beat_from_another_host_stands_on_its_age_alone(tmp_path: Path) -> None:
    registry = tmp_path / "leads.registry"
    beat(registry, pid=2**22 + 1234567, host="elsewhere")
    assert omnigent_agent.heartbeat_problem(registry) is None
    beat(registry, host="elsewhere", written_at=time.time() - 3 * 60 - 1, poll_seconds=5.0)
    assert "stale" in omnigent_agent.heartbeat_problem(registry)
    # a slow poll interval widens the limit: 3 polls of 120 s
    beat(registry, host="elsewhere", written_at=time.time() - 300, poll_seconds=120.0)
    assert omnigent_agent.heartbeat_problem(registry) is None


def test_heartbeat_registries_with_one_stem_keep_their_own_beat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``leads.test`` polled says nothing of ``leads.prod``."""
    test, prod = tmp_path / "leads.test", tmp_path / "leads.prod"
    assert omnigent_agent.heartbeat_path(test) != omnigent_agent.heartbeat_path(prod)
    beat(test)
    assert started(tmp_path, monkeypatch, prod) == 2
    assert "leads.prod.heartbeat" in capsys.readouterr().err
    assert started(tmp_path, monkeypatch, test) == 0


def test_heartbeat_the_escape_flag_starts_anyway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = tmp_path / "leads.registry"
    assert started(tmp_path, monkeypatch, registry, "--no-heartbeat-check") == 0


def test_heartbeat_other_roles_are_not_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a lead is held to it: a worker's start, with no beat, is as before."""
    registry = tmp_path / "leads.registry"
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: FakeOmnigent())
    monkeypatch.chdir(tmp_path)
    assert omnigent_agent.main(lead_start(tmp_path, registry, role="worker")) == 0


def test_reload_outbox_content_change_counts_with_an_unchanged_mtime(tmp_path: Path) -> None:
    script = tmp_path / "s.py"
    script.write_text("x = 1\n")
    ns = script.stat().st_mtime_ns
    seen = {
        "ran": ns,
        "last": ns,
        "sha": omnigent_agent.file_sha256(script),
        "last_sha": omnigent_agent.file_sha256(script),
    }
    assert not omnigent_agent.reloadable(script, seen)
    script.write_text("x = 2\n")
    os.utime(script, ns=(ns, ns))  # replaced, its mtime kept (an install that preserves times)
    assert not omnigent_agent.reloadable(script, seen)  # seen once: it may still be being written
    assert omnigent_agent.reloadable(script, seen)  # unchanged for a look: ready
    script.write_text("x = 1\n")  # touched back to the version run: its content is the same
    seen.update(ran=script.stat().st_mtime_ns, last=script.stat().st_mtime_ns)
    assert not omnigent_agent.reloadable(script, seen)


def test_reload_outbox_a_line_that_cannot_be_posted_keeps_in_the_state_and_goes_out_after_the_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = tmp_path / "omnigent_agent.py"
    script.write_text("x = 1\n")
    registry = tmp_path / "registry"
    report = aged(tmp_path / "a.md", 10)
    registry.write_text(f"a={report}\n")
    og = Fleet(a=[told("brief", 60)])
    og.refuse = 100  # nothing is posted
    execs: list[str] = []

    def execv(path: str, argv: list[str]) -> None:
        execs.append(path)
        raise Stop

    monkeypatch.setattr(omnigent_agent.os, "execv", execv)
    # the same mtime, new content: the reload is the hash's
    ns = script.stat().st_mtime_ns

    def bump(poll: int) -> None:
        if poll == 1:
            script.write_text("x = 2\n")
            os.utime(script, ns=(ns, ns))

    supervised(
        og, registry, monkeypatch, 10, bump, notify="cos", script=script, console=True, fyi="post"
    )
    assert execs == [sys.executable]  # the stuck line did not hold it
    rows = queued(registry)
    assert [r[0] for r in rows] == [f"a t-a: report written: {report}"]
    og.refuse = 0
    og.inbox.clear()
    supervised(og, registry, monkeypatch, 2, notify="cos", console=True, fyi="post")  # the restart
    assert f"Supervisor: a t-a: report written: {report}" in [t for s, t in og.inbox if s == "cos"]
    assert queued(registry) == []


def test_reload_outbox_rows_round_trip() -> None:
    outbox = [
        ("line", ("a", Path("/r.md"), 12.5), "e1", "a", "report"),
        (None, None, "e2", "b", "news"),
    ]
    assert omnigent_agent.outbox_restored(omnigent_agent.outbox_rows(outbox)) == outbox
    assert omnigent_agent.outbox_restored([["bad"], 3]) == []


def test_reload_outbox_a_delivered_row_is_not_replayed_by_a_second_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without --console: a row restored by one restart and delivered is removed from the state file (other keys kept),
    so the next restart posts nothing."""
    registry = tmp_path / "registry"
    registry.write_text(f"a={aged(tmp_path / 'a.md', 10)}\n")
    state = registry.with_suffix(".state.json")
    row = ["Supervisor line", None, "e1", "a", "news"]
    state.write_text(
        json.dumps({**omnigent_agent.fresh_state(), "heads": {"o/r": "abc"}, "outbox": [row]})
    )
    og = Fleet(a=[told("brief", 60)])
    supervised(og, registry, monkeypatch, 2, notify="cos")  # restored, delivered
    assert [t for s, t in og.inbox if "Supervisor line" in t] == ["Supervisor: Supervisor line"]
    saved = json.loads(state.read_text())
    assert saved["outbox"] == [] and saved["heads"] == {"o/r": "abc"}
    og.inbox.clear()
    supervised(og, registry, monkeypatch, 2, notify="cos")  # the second restart
    assert not [t for s, t in og.inbox if "Supervisor line" in t]


def queued(registry: Path) -> list:
    """The rows ``registry`` keeps in the state file it shares with registries of its stem."""
    saved = json.loads(registry.with_suffix(".state.json").read_text())
    return (saved.get("outboxes") or {}).get(str(registry.absolute()), [])


def refused_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, registry: Path, console: bool
) -> tuple[Path, list]:
    """Run ``registry``'s supervisor with every post refused and its script replaced: it re-executes, its report line
    kept in the state file. Returns the report and the file's outbox."""
    script = tmp_path / "omnigent_agent.py"
    script.write_text("x = 1\n")
    report = aged(tmp_path / "a.md", 10)
    registry.write_text(f"a={report}\n")
    og = Fleet(a=[told("brief", 60)])
    og.refuse = 100
    monkeypatch.setattr(omnigent_agent.os, "execv", lambda *a: (_ for _ in ()).throw(Stop()))
    bump = lambda poll: os.utime(script, ns=(10**18, 10**18)) if poll == 1 else None
    supervised(
        og,
        registry,
        monkeypatch,
        10,
        bump,
        notify="cos",
        script=script,
        console=console,
        fyi="post",
    )
    return report, queued(registry)


def test_reload_outbox_a_registry_never_delivers_or_clears_another_with_its_stem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``leads.test`` and ``leads.prod`` share ``leads.state.json``: the queue ``leads.test`` left is its own."""
    test, prod = tmp_path / "leads.test", tmp_path / "leads.prod"
    report, rows = refused_restart(tmp_path, monkeypatch, test, console=True)
    assert rows
    prod.write_text("")
    og = Fleet()
    supervised(og, prod, monkeypatch, 3, notify="other", console=True, fyi="post")
    line = f"Supervisor: a t-a: report written: {report}"
    assert line not in [t for s, t in og.inbox]  # not delivered by prod
    assert queued(test) == rows  # nor cleared
    og2 = Fleet(a=[told("brief", 60)])
    supervised(og2, test, monkeypatch, 2, notify="cos", console=True, fyi="post")
    assert [t for s, t in og2.inbox if t == line]  # its owner still delivers it


def test_reload_outbox_a_non_console_exec_keeps_the_state_already_in_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = tmp_path / "registry"
    registry.write_text("")
    state = registry.with_suffix(".state.json")
    state.write_text(json.dumps({**omnigent_agent.fresh_state(), "heads": {"o/r": "abc"}}))
    _, rows = refused_restart(tmp_path, monkeypatch, registry, console=False)
    saved = json.loads(state.read_text())
    assert rows and saved["heads"] == {"o/r": "abc"}


def test_bootstrap_five_dequeues_of_one_pr_make_one_failed_read_per_sweep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, og = fleet(tmp_path)
    gh = IssueGitHub(monkeypatch)
    gh.unreadable[12] = "down"
    gh.comments += [comment(100 + n, 12, ago=60 - n) for n in range(5)]
    monkeypatch.setattr(omnigent_agent, "PR_POLL_SECONDS", 0.0)
    sweeps: list[int] = []

    def between(poll: int) -> None:
        sweeps.append(len(gh.issue_reads()))

    run(og, registry, monkeypatch, 3, between=between)
    assert sweeps[0] == 1  # five entries, one read in the first sweep
    assert sweeps[1] == 2  # the next sweep reads again


def exec_with_refused_post(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, registry: Path, console: bool, report: str
) -> None:
    """``registry``'s supervisor, its one session ``a`` ended with ``report`` and every post refused, re-executes."""
    script = tmp_path / f"{registry.name}.py"
    script.write_text("x = 1\n")
    path = aged(tmp_path / f"{report}.md", 10)
    registry.write_text(f"a={path}\n")
    og = Fleet(a=[told("brief", 60)])
    og.refuse = 100
    monkeypatch.setattr(omnigent_agent.os, "execv", lambda *a: (_ for _ in ()).throw(Stop()))
    bump = lambda poll: os.utime(script, ns=(10**18, 10**18)) if poll == 1 else None
    supervised(
        og,
        registry,
        monkeypatch,
        10,
        bump,
        notify="cos",
        script=script,
        console=console,
        fyi="post",
    )


def posts_of(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, registry: Path, console: bool
) -> list[str]:
    """What ``registry``'s restarted supervisor posts when posting works again."""
    og = Fleet(a=[told("brief", 60)])
    supervised(og, registry, monkeypatch, 2, notify="cos", console=console, fyi="post")
    return [t for s, t in og.inbox if t.startswith("Supervisor: a t-a")]


@pytest.mark.parametrize("console", [True, False])
def test_reload_outbox_two_registries_with_one_stem_keep_both_queues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, console: bool
) -> None:
    """Both ``leads.test`` and ``leads.prod`` re-execute with a refused post, in the one ``leads.state.json``: each
    keeps its own queue, and a restart delivers its own post alone and clears only its own entry."""
    test, prod = tmp_path / "leads.test", tmp_path / "leads.prod"
    exec_with_refused_post(tmp_path, monkeypatch, test, console, "test-report")
    exec_with_refused_post(tmp_path, monkeypatch, prod, console, "prod-report")
    boxes = json.loads(test.with_suffix(".state.json").read_text())["outboxes"]
    assert set(boxes) == {str(test.absolute()), str(prod.absolute())}
    assert "test-report" in boxes[str(test.absolute())][0][0]
    assert "prod-report" in boxes[str(prod.absolute())][0][0]
    got = posts_of(tmp_path, monkeypatch, test, console)
    assert any("test-report" in t for t in got) and not any("prod-report" in t for t in got)
    assert queued(test) == [] and queued(prod) != []  # only its own entry cleared
    assert (
        str(test.absolute())
        not in json.loads(test.with_suffix(".state.json").read_text())["outboxes"]
    )
    got = posts_of(tmp_path, monkeypatch, prod, console)
    assert any("prod-report" in t for t in got) and not any("test-report" in t for t in got)
    assert queued(prod) == []


def test_reload_outbox_a_non_console_save_is_not_consumed_by_a_registry_with_an_empty_queue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    test, prod = tmp_path / "leads.test", tmp_path / "leads.prod"
    exec_with_refused_post(tmp_path, monkeypatch, test, False, "test-report")
    saved = queued(test)
    assert saved
    prod.write_text("")
    og = Fleet()
    supervised(og, prod, monkeypatch, 3, notify="other", console=False)
    assert not og.inbox and queued(test) == saved  # the other registry delivers and clears nothing
    assert any("test-report" in t for t in posts_of(tmp_path, monkeypatch, test, False))


@pytest.mark.parametrize("console", [True, False])
def test_reload_outbox_a_partly_drained_legacy_queue_moves_to_its_registrys_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, console: bool
) -> None:
    """An older file's top-level ``outbox`` (no owner) of two rows: ``leads.test`` restores both, delivers one and
    keeps retrying the other. The legacy keys are cleared and the kept row is in ``leads.test``'s entry, which
    ``leads.prod`` never takes and ``leads.test`` delivers later."""
    test, prod = tmp_path / "leads.test", tmp_path / "leads.prod"
    test.write_text("")
    prod.write_text("")
    rows = [["first line", None, "e1", "a", "news"], ["second line", None, "e2", "a", "news"]]
    state = test.with_suffix(".state.json")
    state.write_text(json.dumps({**omnigent_agent.fresh_state(), "outbox": rows}))
    og = Fleet(a=[told("brief", 60)])
    posted = [0]
    real = og.send

    def send(sid: str, text: str) -> None:
        if text == "Supervisor: second line":
            raise omnigent_agent.Fail("HTTP 503")  # the second row keeps failing
        posted[0] += 1
        real(sid, text)

    og.send = send  # type: ignore[method-assign]
    supervised(og, test, monkeypatch, 3, notify="cos", console=console, fyi="post")
    saved = json.loads(state.read_text())
    assert [t for s, t in og.inbox if t == "Supervisor: first line"] == ["Supervisor: first line"]
    assert not saved["outbox"] and saved.get("outbox_owner") is None  # the legacy keys are cleared
    assert [r[0] for r in queued(test)] == ["second line"]
    other = Fleet(a=[told("brief", 60)])
    supervised(other, prod, monkeypatch, 3, notify="cos", console=console, fyi="post")
    assert not [t for s, t in other.inbox if "second line" in t]  # prod never takes it
    later = Fleet(a=[told("brief", 60)])
    supervised(later, test, monkeypatch, 2, notify="cos", console=console, fyi="post")
    assert "Supervisor: second line" in [t for s, t in later.inbox]
    assert queued(test) == []


def test_reload_outbox_another_registrys_legacy_queue_is_left_as_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A top-level ``outbox`` an older file names another registry's is neither restored nor cleared."""
    test, prod = tmp_path / "leads.test", tmp_path / "leads.prod"
    test.write_text("")
    row = ["theirs", None, "e1", "a", "news"]
    state = test.with_suffix(".state.json")
    state.write_text(
        json.dumps(
            {**omnigent_agent.fresh_state(), "outbox": [row], "outbox_owner": str(prod.absolute())}
        )
    )
    og = Fleet()
    supervised(og, test, monkeypatch, 3, notify="cos", console=True, fyi="post")
    assert not [t for s, t in og.inbox if "theirs" in t]
    saved = json.loads(state.read_text())
    assert saved["outbox"] == [row] and saved["outbox_owner"] == str(prod.absolute())
