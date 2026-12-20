"""The supervisor runs the session housekeeping a `land` event asks for, which `land` no longer starts (#4682): on a
`waiting` one it adds the PR to its lead's `omni.pr` list (`own_pr`), on an `ok` one it finishes the PR's kept worker
sessions (`reap --merged --pr`), once per event ref and state.

The seam is `supervise_registry` with test_omnigent_agent's followed lead and a fake Omnigent that keeps each session's
labels and parent, so `pr_lead`, `own_pr` and `reap` run as they do on a server. The events come from
`read_loop_events` (events.py's `read` rows) and, in the slow test, from a real bare remote written by events.py."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest
from test_omnigent_agent import Fleet, Lead, ending, following, omnigent_agent, supervised, told

PR_LABEL = omnigent_agent.PR_LABEL
WAIT = "STILL WORKING: landing"


class Labelled(Lead):
    """The followed lead ``a`` and the sessions in ``rows``, each with its labels and parent as the server keeps them:
    ``info`` and the session listing read them, ``label`` merges into them and ``archive`` marks the session."""

    def __init__(self, rows: dict[str, dict[str, Any]]) -> None:
        super().__init__(told("brief", 4000), ending(WAIT, 60))
        self.snap = {"status": "running"}
        self.sessions = {"a": {"labels": {"omni.role": "lead"}, "parent": ""}, **rows}
        self.listings = 0  # the reads of the live listing ``pr_workers`` makes: one per reap
        self.refused = 0  # the next archives that fail, as a server answering 503 does

    def archive(self, sid: str) -> None:
        if self.refused:
            self.refused -= 1
            raise omnigent_agent.Fail(f"POST /v1/sessions/{sid}/archive: HTTP 503")
        super().archive(sid)

    def owned(self) -> list[tuple[str, dict]]:
        """The ``omni.pr`` label writes, apart from the supervisor's status labels."""
        return [(sid, labels) for sid, labels in self.labels if PR_LABEL in labels]

    def info(self, sid: str) -> dict:
        row = self.sessions.get(sid, {})
        return {
            **Fleet.info(self, sid),  # not Lead's, which gives every session the lead's ``snap``
            "labels": dict(row.get("labels") or {}),
            "parent_session_id": row.get("parent") or None,
            "archived": sid in self.archived,
            **(self.snap if sid == "a" else {}),
        }

    def label(self, sid: str, labels: dict[str, str]) -> None:
        super().label(sid, labels)
        self.sessions.setdefault(sid, {"labels": {}, "parent": ""})["labels"].update(labels)

    def call(self, method: str, path: str, body: object = None) -> dict:
        assert method == "GET" and path.startswith("/v1/sessions?"), path
        archived_too = "include_archived=true" in path
        self.listings += not archived_too
        return {
            "data": [
                {
                    "id": sid,
                    "labels": dict(row.get("labels") or {}),
                    "parent_session_id": row.get("parent") or None,
                    "archived": sid in self.archived,
                    "status": "idle",
                }
                for sid, row in self.sessions.items()
                if archived_too or sid not in self.archived
            ]
        }


def event(branch: str, state: str, pr: int, sha: str = "e1", kind: str = "land") -> dict:
    """A loop event (`land` unless ``kind``) as events.py's `read` returns it."""
    return {
        "kind": kind,
        "branch": branch,
        "ref": f"refs/loop/{kind}/{branch}",
        "sha": sha,
        "state": state,
        "seq": 1,
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "beat_s": 300,
        "url": f"https://github.com/o/r/pull/{pr}",
        "changed": time.time(),
    }


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """`gh` answering every issue read with a closed (merged) PR, and anything else with nothing; its calls."""
    calls: list[tuple[str, ...]] = []

    def gh(*args: str, **_: object) -> str:
        calls.append(args)
        if args[:1] == ("api",) and "/issues/" in args[-1]:
            return '{"state": "closed"}'
        return "[]"

    monkeypatch.setattr(omnigent_agent, "gh", gh)
    monkeypatch.setattr(omnigent_agent, "EVENT_SECONDS", 0.0)
    return calls


def events_on(monkeypatch: pytest.MonkeyPatch, rows: list[dict]) -> None:
    monkeypatch.setattr(omnigent_agent, "read_loop_events", lambda cwd=None: list(rows))


def landed_lines(out: str, pr: int) -> list[str]:
    return [line for line in out.splitlines() if f"o/r#{pr} landed:" in line]


def test_a_merged_land_event_reaps_the_prs_kept_workers_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    github: list,
) -> None:
    og = Labelled(
        {
            "w": {"labels": {PR_LABEL: "o/r#12", "omni.role": "worker"}, "parent": "a"},
            "other": {"labels": {PR_LABEL: "o/r#13", "omni.role": "worker"}, "parent": "a"},
            # PR 12 of another repository: its number matches, its repository does not
            "elsewhere": {"labels": {PR_LABEL: "x/y#12", "omni.role": "worker"}, "parent": "a"},
        }
    )
    events_on(monkeypatch, [event("feat", "ok", 12)])
    supervised(og, following(tmp_path), monkeypatch, 3, notify="cos", console=True, fyi="post")
    assert og.archived == ["w"]  # neither PR 13's worker nor x/y#12's is this event's
    assert og.listings == 1  # one reap, though three polls read the event
    lines = landed_lines(capsys.readouterr().out, 12)
    assert len(lines) == 1 and "w t-w: archived (idle)" in lines[0]


def test_a_queued_land_event_labels_the_prs_lead_once_though_the_event_beats(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    github: list,
) -> None:
    # the lead started the PR's worker: `pr_lead` finds it up the worker's parent chain, and `own_pr` makes it the label
    og = Labelled({"w": {"labels": {PR_LABEL: "o/r#13", "omni.role": "worker"}, "parent": "a"}})
    rows = [event("feat2", "waiting", 13)]
    events_on(monkeypatch, rows)
    beat = lambda poll: rows.__setitem__(0, event("feat2", "waiting", 13, sha=f"beat{poll}"))
    supervised(
        og, following(tmp_path), monkeypatch, 3, beat, notify="cos", console=True, fyi="post"
    )
    assert og.owned() == [("a", {PR_LABEL: "o/r#13"})]
    assert og.archived == []  # a queued PR finishes no worker
    out = capsys.readouterr().out
    assert out.count("a: owns o/r#13") == 1 and "already owns" not in out


def test_a_queued_land_event_of_a_pr_no_lead_owns_is_said_and_labels_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    github: list,
) -> None:
    og = Labelled({})
    events_on(monkeypatch, [event("feat9", "waiting", 9)])
    supervised(og, following(tmp_path), monkeypatch, 2, notify="cos", console=True, fyi="post")
    assert og.owned() == []
    assert capsys.readouterr().out.count("o/r#9 queued to land: no lead owns it") == 1


def test_a_restart_does_not_act_on_a_land_event_again(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    github: list,
) -> None:
    og = Labelled({"w": {"labels": {PR_LABEL: "o/r#12"}, "parent": "a"}})
    events_on(monkeypatch, [event("feat", "ok", 12)])
    registry = following(tmp_path)
    supervised(og, registry, monkeypatch, 1, notify="cos", console=True, fyi="post")
    supervised(og, registry, monkeypatch, 1, notify="cos", console=True, fyi="post")
    assert og.listings == 1 and len(landed_lines(capsys.readouterr().out, 12)) == 1
    done = json.loads(registry.with_suffix(".state.json").read_text())["land_done"]
    assert [key.split("\0")[1:] for key in done] == [["refs/loop/land/feat", "ok"]]


def test_a_land_event_that_failed_or_needs_the_owner_and_another_kinds_end_are_left_alone(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    github: list,
) -> None:
    og = Labelled({"w": {"labels": {PR_LABEL: "o/r#12"}, "parent": "a"}})
    rows = [
        event("feat", "failed", 12),
        event("feat2", "needs-owner", 12),
        event("feat", "ok", 12, kind="verifier"),  # a verifier's `ok` is a verdict, not a merge
    ]
    events_on(monkeypatch, rows)
    supervised(og, following(tmp_path), monkeypatch, 2, notify="cos", console=True, fyi="post")
    assert og.archived == [] and og.owned() == [] and og.listings == 0


def test_a_land_ref_that_is_gone_is_forgotten_so_a_new_land_of_its_branch_acts_again(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    github: list,
) -> None:
    og = Labelled({})
    rows = [event("feat9", "waiting", 9)]
    events_on(monkeypatch, rows)
    # land clears a merged PR's refs; a later PR from the same branch name lands anew
    steps = {1: lambda: rows.clear(), 2: lambda: rows.append(event("feat9", "waiting", 9, "e2"))}
    supervised(
        og,
        following(tmp_path),
        monkeypatch,
        3,
        lambda poll: steps[poll](),
        notify="cos",
        console=True,
        fyi="post",
    )
    assert capsys.readouterr().out.count("o/r#9 queued to land: no lead owns it") == 2


def test_a_reap_that_raises_is_logged_and_tried_again_next_poll(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    github: list,
) -> None:
    og = Labelled({"w": {"labels": {PR_LABEL: "o/r#12"}, "parent": "a"}})
    events_on(monkeypatch, [event("feat", "ok", 12)])
    real, tries = omnigent_agent.reap, []

    def flaky(*a: Any, **k: Any) -> Any:
        tries.append(1)
        if len(tries) == 1:
            raise omnigent_agent.Fail("GET /v1/sessions: HTTP 503")
        return real(*a, **k)

    monkeypatch.setattr(omnigent_agent, "reap", flaky)
    supervised(og, following(tmp_path), monkeypatch, 3, notify="cos", console=True, fyi="post")
    assert len(tries) == 2 and og.archived == ["w"]
    assert "o/r#12: land event not acted on: GET /v1/sessions: HTTP 503" in capsys.readouterr().err


def test_a_finish_that_fails_is_logged_once_and_tried_again_until_the_worker_is_archived(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    github: list,
) -> None:
    og = Labelled({"w": {"labels": {PR_LABEL: "o/r#12"}, "parent": "a"}})
    og.refused = 2  # the first two polls' archives answer 503
    events_on(monkeypatch, [event("feat", "ok", 12)])
    supervised(og, following(tmp_path), monkeypatch, 4, notify="cos", console=True, fyi="post")
    assert og.archived == ["w"] and og.listings == 3  # a reap per poll until one finished it
    out, err = capsys.readouterr()
    assert err.count("o/r#12: land event not acted on: w t-w: finish failed: ") == 1
    lines = landed_lines(out, 12)
    assert len(lines) == 1 and "w t-w: archived (idle)" in lines[0]


def test_a_worker_kept_because_its_pr_was_not_read_is_tried_again_once_it_reads(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    github: list,
) -> None:
    og = Labelled({"w": {"labels": {PR_LABEL: "o/r#12"}, "parent": "a"}})
    events_on(monkeypatch, [event("feat", "ok", 12)])
    answered, unread = omnigent_agent.gh, [2]  # the first two reads of the PR's state fail

    def gh(*args: str, **kw: object) -> str:
        if unread[0] and "/issues/" in args[-1]:
            unread[0] -= 1
            raise omnigent_agent.Fail("HTTP 502")
        return answered(*args, **kw)

    monkeypatch.setattr(omnigent_agent, "gh", gh)
    supervised(og, following(tmp_path), monkeypatch, 4, notify="cos", console=True, fyi="post")
    assert og.archived == ["w"] and og.listings == 3
    out, err = capsys.readouterr()
    assert err.count("o/r#12: land event not acted on: w t-w: kept (o/r#12 not read (") == 1
    assert len(landed_lines(out, 12)) == 1


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


# spawns git: a bare remote and events.py's emit and ls-remote, the real read this housekeeping rides on
@pytest.mark.slow
def test_land_events_on_a_real_remote_label_the_lead_then_reap_the_worker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    github: list,
) -> None:
    events = omnigent_agent._load_events()
    bare, work = tmp_path / "origin.git", tmp_path / "clone"
    git(tmp_path, "init", "-q", "--bare", str(bare))
    git(tmp_path, "clone", "-q", str(bare), str(work))
    monkeypatch.chdir(work)
    monkeypatch.setattr(omnigent_agent, "EVENTS", events)
    # conftest stubs the read in every module but its own list: this test reads the real remote
    monkeypatch.setattr(omnigent_agent, "read_loop_events", lambda cwd=None: events.read(cwd=cwd))
    og = Labelled({"w": {"labels": {PR_LABEL: "o/r#12", "omni.role": "worker"}, "parent": "a"}})
    url = "https://github.com/o/r/pull/12"
    events.emit("land", "feat", "waiting", url=url, cwd=work)
    registry = following(tmp_path)
    merge = lambda poll: events.emit("land", "feat", "ok", url=url, cwd=work)
    supervised(og, registry, monkeypatch, 3, merge, notify="cos", console=True, fyi="post")
    assert og.owned() == [("a", {PR_LABEL: "o/r#12"})]
    assert og.archived == ["w"] and og.listings == 1
