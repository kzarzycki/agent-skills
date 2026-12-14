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

    def gh(self, *args: str, timeout: float = 0) -> str:
        path = next((a for a in args if a.startswith("repos/")), "")
        if one := re.fullmatch(r"repos/o/r/issues/(\d+)", path):
            self.calls.append(args)
            out = json.dumps({"number": int(one[1]), "state": self.states.get(int(one[1]), "open")})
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


def test_bootstrap_a_failed_open_read_tells_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The open state unread (the plain GitHub fake serves no issue row): the dequeue is told, as before the check."""
    registry, og = fleet(tmp_path)
    labelled(og, 12)
    gh = GitHub(monkeypatch)
    gh.comments.append(comment(100, 12, ago=60))
    run(og, registry, monkeypatch, 3)
    assert relays(og, 12)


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


def test_bootstrap_seeds_a_followed_leads_idle_clock_from_its_last_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The idle clock of a lead that went idle an hour ago starts an hour back, not at the restart."""
    registry = tmp_path / "registry"
    registry.write_text(f"a={tmp_path / 'a.md'}\t{tmp_path / 'a.md.brief'}\tfollow\n")
    og = Lead(told("brief", 7200), ending("STILL WORKING: waiting", 3600))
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


def beat(registry: Path, **fields: object) -> Path:
    path = registry.with_suffix(".heartbeat")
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
    path = registry.with_suffix(".heartbeat")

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
    path = registry.with_suffix(".heartbeat")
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
    rows = json.loads(registry.with_suffix(".state.json").read_text())["outbox"]
    assert [r[0] for r in rows] == [f"a t-a: report written: {report}"]
    og.refuse = 0
    og.inbox.clear()
    supervised(og, registry, monkeypatch, 2, notify="cos", console=True, fyi="post")  # the restart
    assert f"Supervisor: a t-a: report written: {report}" in [t for s, t in og.inbox if s == "cos"]
    assert json.loads(registry.with_suffix(".state.json").read_text())["outbox"] == []


def test_reload_outbox_rows_round_trip() -> None:
    outbox = [
        ("line", ("a", Path("/r.md"), 12.5), "e1", "a", "report"),
        (None, None, "e2", "b", "news"),
    ]
    assert omnigent_agent.outbox_restored(omnigent_agent.outbox_rows(outbox)) == outbox
    assert omnigent_agent.outbox_restored([["bad"], 3]) == []
