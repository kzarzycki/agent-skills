"""#3697: deterministic supervisor detection & recovery for dead runners, free host-lock waits,
active-lead archive guard + archived-parent child finish, wedged queued turns, retry storms,
and lead context bloat."""

import fcntl
import os
import time
from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401

omnigent_agent = base.omnigent_agent


class FullLeads(base.Leads):
    """``Leads`` double that also supports ``GET /v1/sessions`` listing, ``children``, and ``archive``."""

    def __init__(self, **histories: list[dict]) -> None:
        super().__init__(**histories)
        self.sessions_rows: list[dict] = []
        self.children_map: dict[str, list[str]] = {}
        self.archived: list[str] = []
        self.usage_by_sid: dict[str, dict] = {}
        self.telemetry_rows: list[dict] = []
        self.telemetry_calls = 0
        self.files: dict[tuple[str, str], str] = {}
        self.host_id = "local-host"

    def children(self, sid: str) -> list[str]:
        return list(self.children_map.get(sid, []))

    def listing(self, *, archived: bool = False) -> list[dict]:
        return [r for r in self.sessions_rows if archived or not r.get("archived")]

    def read_file(self, sid: str, path: str) -> str:
        key = (sid, path)
        if key not in self.files:
            raise omnigent_agent.Gone(f"{path} not found")
        return self.files[key]

    def archive(self, sid: str) -> None:
        self.archived.append(sid)
        self.snaps.setdefault(sid, {})["archived"] = True

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        if method == "GET" and path.startswith("/v1/sessions?"):
            return {"data": list(self.sessions_rows), "has_more": False}
        if method == "GET" and path.startswith("/v1/usage/telemetry"):
            self.telemetry_calls += 1
            return {"sessions": list(self.telemetry_rows)}
        if method == "GET" and "?include_usage=true" in path:
            sid = path.split("/v1/sessions/", 1)[1].split("?", 1)[0]
            return {**self.info(sid), **self.usage_by_sid.get(sid, {})}
        return {}


# --- 1. Dead-runner watchdog -------------------------------------------------------------------


def test_dead_runner_watchdog_auto_revives_done_coordinator_without_spamming_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    leads_reg = tmp_path / "app-leads.registry"
    leads_reg.write_text("")
    registry = tmp_path / "registry"
    registry.write_text(f"pm={tmp_path / 'pm.md'}\tfollow\tleads={leads_reg}\n")
    og = FullLeads(pm=[base.told("brief", 3600), base.ending("DONE: swept board", 3500)])
    og.offline.add("pm")

    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)

    assert og.retried == ["pm"]
    # Coordinator ended DONE: revived in place via retry, no user message injected into transcript.
    assert [t for s, t in og.inbox if s == "pm"] == []
    assert [
        p for p in base.posted(og) if "runner offline" in p or "runner stayed offline" in p
    ] == []
    assert "pm" not in base.state_of(registry)["dead_runner"]


def test_dead_runner_watchdog_auto_revives_offline_notify_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = base.follows(tmp_path, "a")
    og = FullLeads(a=[base.told("brief", 60), base.ending("STILL WORKING: waiting on CI", 30)])
    og.offline.add("cos")

    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)

    assert og.retried == ["cos"]
    assert "cos" not in base.state_of(registry)["dead_runner"]


def test_dead_runner_watchdog_bounded_backoff_and_escalation_when_revive_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    monkeypatch.setattr(omnigent_agent, "DEAD_RUNNER_BACKOFF_SECONDS", (10.0, 20.0, 30.0))
    leads_reg = tmp_path / "app-leads.registry"
    leads_reg.write_text("")
    registry = tmp_path / "registry"
    registry.write_text(f"pm={tmp_path / 'pm.md'}\tfollow\tleads={leads_reg}\n")
    og = FullLeads(pm=[base.told("brief", 3600), base.ending("DONE: all clear", 3500)])
    og.offline.add("pm")
    attempts: list[str] = []

    def fail_retry(sid: str) -> dict:
        attempts.append(sid)
        return {"recovered": False, "recovery": "no_host"}

    monkeypatch.setattr(og, "retry", fail_retry)

    clock = [1_700_000_000.0]
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: clock[0])

    # Poll 1: attempt 1 fails, sets backoff +10s -> no escalation yet.
    base.supervised(og, registry, monkeypatch, 1, notify="cos", console=True)
    assert len(attempts) == 1
    assert [p for p in base.posted(og) if "runner offline" in p] == []

    # Poll 2 at +5s (inside backoff): skipped.
    clock[0] += 5.0
    base.supervised(og, registry, monkeypatch, 1, notify="cos", console=True)
    assert len(attempts) == 1

    # Poll 3 at +11s: attempt 2 fails, backoff +20s.
    clock[0] += 6.0
    base.supervised(og, registry, monkeypatch, 1, notify="cos", console=True)
    assert len(attempts) == 2
    assert [p for p in base.posted(og) if "runner offline" in p] == []

    # Poll 4 at +32s: attempt 3 fails -> escalates once via dead-runner.
    clock[0] += 21.0
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert len(attempts) == 3
    posts = [p for p in base.posted(og) if "runner offline" in p]
    assert len(posts) == 1 and "pm" in posts[0]

    # Poll 5 much later: does not retry or re-escalate past cap.
    clock[0] += 3600.0
    og.inbox.clear()
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert len(attempts) == 3
    assert base.posted(og) == []


def test_dead_runner_watchdog_skips_when_host_is_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    leads_reg = tmp_path / "app-leads.registry"
    leads_reg.write_text("")
    registry = tmp_path / "registry"
    registry.write_text(f"pm={tmp_path / 'pm.md'}\tfollow\tleads={leads_reg}\n")
    og = FullLeads(pm=[base.told("brief", 3600), base.ending("DONE: clear", 3500)])
    og.offline.add("pm")
    og.snaps["pm"] = {"host_online": False}

    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert og.retried == []


def test_dead_runner_watchdog_takes_over_active_lead_after_overdue_first_revive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    monkeypatch.setattr(omnigent_agent, "DEAD_RUNNER_BACKOFF_SECONDS", (10.0, 20.0, 30.0))
    registry = base.follows(tmp_path, "lead1")
    clock = [1_700_000_000.0]
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: clock[0])

    og = FullLeads(
        lead1=[base.told("brief", 300), base.ending("STILL WORKING: waiting on CI", 100)]
    )
    og.offline.add("lead1")
    attempts: list[str] = []

    def fail_retry(sid: str) -> dict:
        attempts.append(sid)
        return {"recovered": False, "recovery": "runner_dead"}

    monkeypatch.setattr(og, "retry", fail_retry)

    # Poll 1: overdue() handles the single first offline revive; watchdog must NOT double-retry.
    base.supervised(og, registry, monkeypatch, 1, notify="cos", console=True)
    assert attempts == ["lead1"]
    assert [p for p in base.posted(og) if "runner offline" in p] == []

    # Poll 2: runner still offline -> watchdog takes over (attempt 1 of 3).
    clock[0] += 5.0
    base.supervised(og, registry, monkeypatch, 1, notify="cos", console=True)
    assert len(attempts) == 2

    # Poll 3 (+11s past 10s backoff): watchdog attempt 2 of 3.
    clock[0] += 11.0
    base.supervised(og, registry, monkeypatch, 1, notify="cos", console=True)
    assert len(attempts) == 3

    # Poll 4 (+21s past 20s backoff): watchdog attempt 3 of 3 fails -> escalates dead-runner.
    clock[0] += 21.0
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert len(attempts) == 4
    posts = [p for p in base.posted(og) if "runner offline" in p]
    assert len(posts) == 1 and "lead1" in posts[0]


def test_dead_runner_watchdog_rereads_coordinator_after_overdue_revive_no_double_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    leads_reg = tmp_path / "app-leads.registry"
    leads_reg.write_text("")
    registry = tmp_path / "registry"
    registry.write_text(f"pm={tmp_path / 'pm.md'}\tfollow\tleads={leads_reg}\n")
    # Active (non-DONE) coordinator offline: overdue() revives it in poll 1; watchdog must re-read
    # fresh og.info() rather than stale looks[] and avoid calling retry() a second time.
    og = FullLeads(pm=[base.told("brief", 300), base.ending("STILL WORKING: waiting on lead", 100)])
    og.offline.add("pm")

    base.supervised(og, registry, monkeypatch, 1, notify="cos", console=True)
    assert og.retried == ["pm"]


# --- 2. Unwatched host/lock wait detection -----------------------------------------------------


def test_host_wait_wakes_lead_when_stale_lock_file_has_free_flock_past_15m(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = tmp_path / "host-build.lock"
    lock.write_text("stale holder info\n")  # text present, but flock is FREE
    registry = base.follows(tmp_path, "a")
    og = FullLeads(
        a=[
            base.told("brief", 2000),
            base.ending(f"STILL WORKING: waiting on host build lock {lock}", 1000),
        ]
    )
    og.snaps["a"] = {"host_id": "local-host"}

    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)

    sent = [t for s, t in og.inbox if s == "a"]
    assert len(sent) == 1
    assert "host/lock wait appears clear" in sent[0]
    assert f"flock free on {lock}" in sent[0]

    # Second run on same progress_at does not re-wake.
    og.inbox.clear()
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert [t for s, t in og.inbox if s == "a"] == []


def test_host_wait_stays_quiet_when_flock_is_held_or_idle_under_15m(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = tmp_path / "busy-build.lock"
    lock.write_text("active holder\n")
    fd = os.open(lock, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        registry = base.follows(tmp_path, "a")
        og = FullLeads(
            a=[
                base.told("brief", 2000),
                base.ending(f"STILL WORKING: waiting on host build lock {lock}", 1000),
            ]
        )
        og.snaps["a"] = {"host_id": "local-host"}
        base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
        assert [t for s, t in og.inbox if s == "a"] == []
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)

    # Free lock, but idle only 10m (< 15m): still quiet.
    (tmp_path / "sub").mkdir(exist_ok=True)
    registry2 = base.follows(tmp_path / "sub", "b")
    og2 = FullLeads(
        b=[
            base.told("brief", 700),
            base.ending(f"STILL WORKING: waiting on host build lock {lock}", 600),
        ]
    )
    og2.snaps["b"] = {"host_id": "local-host"}
    base.supervised(og2, registry2, monkeypatch, 2, notify="cos", console=True)
    assert [t for s, t in og2.inbox if s == "b"] == []


def test_host_wait_supports_custom_probe_for_remote_host_builds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = base.follows(tmp_path, "a")
    og = FullLeads(
        a=[
            base.told("brief", 2000),
            base.ending("STILL WORKING: waiting on remote build lock /tmp/remote-build.lock", 1000),
        ]
    )
    base.supervised(
        og,
        registry,
        monkeypatch,
        2,
        notify="cos",
        console=True,
        host_wait_probe=lambda _og, _sid, _info, _txt: (
            "zero matching build processes on remote host"
        ),
    )
    sent = [t for s, t in og.inbox if s == "a"]
    assert len(sent) == 1 and "zero matching build processes" in sent[0]


def test_probe_host_wait_far_host_exited_holder_pid_and_absent_lock() -> None:
    og = FullLeads()
    og.host_id = "local-host"
    remote_info = {"host_id": "remote-box"}
    og.files[("a", "/tmp/remote-build.lock")] = "pid=4321\n"
    why = omnigent_agent._probe_host_wait(
        og, "a", remote_info, "STILL WORKING: waiting on /tmp/remote-build.lock"
    )
    assert why == "lock /tmp/remote-build.lock holder pid 4321 exited"

    # When holder /proc/<pid>/stat still exists, lock is held -> empty string.
    og.files[("a", "/proc/4321/stat")] = "4321 (build) R 1"
    assert (
        omnigent_agent._probe_host_wait(
            og, "a", remote_info, "STILL WORKING: waiting on /tmp/remote-build.lock"
        )
        == ""
    )

    # Absent remote lock file -> confirmed clear.
    og.files.clear()
    assert (
        omnigent_agent._probe_host_wait(
            og, "a", remote_info, "STILL WORKING: waiting on /tmp/remote-build.lock"
        )
        == "lock /tmp/remote-build.lock absent on host"
    )


# --- 3. Active-lead archive guard & wake-on-child-finish ---------------------------------------


def test_finish_delivered_and_sweep_refuse_archiving_lead_with_running_children_or_still_working(
    tmp_path: Path,
) -> None:
    og = FullLeads(
        lead_kids=[base.told("brief", 7200), base.ending("DONE: waiting", 7000)],
        kid_run=[base.told("verify", 100)],
        lead_still=[
            base.told("brief", 7200),
            base.ending("STILL WORKING: waiting on merge queue", 7000),
        ],
        lead_done=[base.told("brief", 7200), base.ending("DONE: PR #9 merged", 7000)],
    )
    og.snaps["lead_kids"] = {"status": "idle", "labels": {"omni.role": "lead"}}
    og.snaps["kid_run"] = {"status": "running", "labels": {"omni.role": "verifier"}}
    og.children_map["lead_kids"] = ["kid_run"]
    og.snaps["lead_still"] = {"status": "idle", "labels": {"omni.role": "lead"}}
    og.snaps["lead_done"] = {"status": "idle", "labels": {"omni.role": "lead"}}

    line_kids, bad_kids = omnigent_agent.finish_delivered(og, "lead_kids", settled=False)
    assert not bad_kids and "kept (running children: kid_run)" in line_kids
    assert "lead_kids" not in og.archived

    line_still, bad_still = omnigent_agent.finish_delivered(og, "lead_still", settled=False)
    assert not bad_still and "kept (active STILL WORKING lead)" in line_still
    assert "lead_still" not in og.archived

    # A finished DONE lead with no running children still archives cleanly.
    line_done, bad_done = omnigent_agent.finish_delivered(og, "lead_done", settled=False)
    assert not bad_done and "archived" in line_done
    assert "lead_done" in og.archived

    # Explicit `reap --force <sid>` (force=True, named=True) still archives an idle STILL WORKING lead.
    line_force, bad_force = omnigent_agent.finish_delivered(
        og, "lead_still", settled=False, force=True, named=True
    )
    assert not bad_force and "archived" in line_force
    assert "lead_still" in og.archived


def test_sweep_keeps_lead_with_running_children_or_active_still_working() -> None:
    now = time.time()
    og = FullLeads(
        lead_kids=[base.told("brief", 7200), base.ending("DONE: waiting", 7000)],
        kid_run=[base.told("verify", 100)],
        lead_still=[
            base.told("brief", 7200),
            base.ending("STILL WORKING: waiting on merge queue", 7000),
        ],
        lead_done=[base.told("brief", 7200), base.ending("DONE: PR #9 merged", 7000)],
    )
    og.snaps["lead_kids"] = {
        "id": "lead_kids",
        "title": "lead with kid",
        "status": "idle",
        "updated_at": now - 7200,
        "labels": {"omni.role": "lead"},
    }
    og.snaps["kid_run"] = {
        "id": "kid_run",
        "title": "verifier",
        "status": "running",
        "updated_at": now - 10,
        "labels": {"omni.role": "verifier"},
    }
    og.children_map["lead_kids"] = ["kid_run"]
    og.snaps["lead_still"] = {
        "id": "lead_still",
        "title": "active lead",
        "status": "idle",
        "updated_at": now - 7200,
        "labels": {"omni.role": "lead"},
    }
    og.snaps["lead_done"] = {
        "id": "lead_done",
        "title": "done lead",
        "status": "idle",
        "updated_at": now - 7200,
        "labels": {"omni.role": "lead"},
    }
    og.sessions_rows = [
        og.snaps["lead_kids"],
        og.snaps["kid_run"],
        og.snaps["lead_still"],
        og.snaps["lead_done"],
    ]

    dry_lines, _dry_talked, dry_failed = omnigent_agent.sweep(og, idle_seconds=3600, dry_run=True)
    assert not dry_failed
    assert any("lead_kids" in ln and "kept (running children: kid_run)" in ln for ln in dry_lines)
    assert any("lead_still" in ln and "kept (active STILL WORKING lead)" in ln for ln in dry_lines)
    assert any("lead_done" in ln and "would archive" in ln for ln in dry_lines)
    assert og.archived == []

    lines, _talked, failed = omnigent_agent.sweep(og, idle_seconds=3600)
    assert not failed
    assert any("lead_kids" in ln and "kept (running children: kid_run)" in ln for ln in lines)
    assert any("lead_still" in ln and "kept (active STILL WORKING lead)" in ln for ln in lines)
    assert "lead_kids" not in og.archived
    assert "lead_still" not in og.archived
    assert "lead_done" in og.archived


def test_session_active_children_ignores_self_loop_and_mismatched_parent() -> None:
    og = FullLeads()
    og.snaps["lead"] = {"id": "lead", "status": "idle"}
    og.snaps["other_kid"] = {
        "id": "other_kid",
        "status": "running",
        "parent_session_id": "other_parent",
    }
    og.snaps["real_kid"] = {
        "id": "real_kid",
        "status": "running",
        "parent_session_id": "lead",
    }
    og.snaps["sibling_card"] = {
        "id": "sibling_card",
        "status": "idle",
        "pending_elicitations": [{"elicitation_id": "question_1", "params": {"message": "Go?"}}],
    }

    # Unfiltered/cyclic listing containing sid itself ignores entries without parent_session_id==sid.
    og.children = lambda _p: ["lead", "sibling_card", "other_kid"]  # type: ignore[method-assign]
    assert omnigent_agent._session_active_children(og, "lead") == []

    # Even with a cyclic listing, an entry explicitly naming sid as parent is still detected.
    og.children = lambda _p: ["lead", "sibling_card", "other_kid", "real_kid"]  # type: ignore[method-assign]
    assert omnigent_agent._session_active_children(og, "lead") == ["real_kid"]

    # Filtered listing without self skips entries whose parent_session_id belongs to another parent.
    og.children = lambda _p: ["other_kid", "real_kid"]  # type: ignore[method-assign]
    assert omnigent_agent._session_active_children(og, "lead") == ["real_kid"]


def test_archived_parent_child_finish_emits_deterministic_recovery_event_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "other")
    now = time.time()
    og = FullLeads(
        other=[base.told("brief", 60), base.ending("STILL WORKING: waiting on CI", 30)],
        child1=[base.told("verify PR", 300), base.ending("DONE: SATISFIED yes", 5)],
    )
    og.snaps["parent1"] = {
        "id": "parent1",
        "parent_session_id": "other",  # the registry's lead started it (#3945)
        "title": "PR #42 lead",
        "status": "idle",
        "archived": True,
        "updated_at": now - 120,
        "labels": {"omni.role": "lead"},
    }
    og.snaps["child1"] = {
        "id": "child1",
        "title": "pr42-verifier-p1",
        "status": "idle",
        "archived": False,
        "parent_session_id": "parent1",
        "updated_at": now - 5,
    }
    og.sessions_rows = [og.snaps["parent1"], og.snaps["child1"]]

    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    posts = [p for p in base.posted(og) if "while parent is archived" in p]
    assert len(posts) == 1
    assert (
        "parent1" in posts[0] and "child1" in posts[0] and "relay --unarchive parent1" in posts[0]
    )

    # Restarting does not duplicate the recovery event for the same child end.
    og.inbox.clear()
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert [p for p in base.posted(og) if "while parent is archived" in p] == []


def test_archived_parent_child_finish_ignores_child_finished_before_parent_archived(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "other")
    now = time.time()
    og = FullLeads(
        other=[base.told("brief", 60), base.ending("STILL WORKING: waiting on CI", 30)],
        old_child=[base.told("verify PR", 7200), base.ending("DONE: SATISFIED yes", 3600)],
    )
    og.snaps["parent_old"] = {
        "id": "parent_old",
        "parent_session_id": "other",  # the registry's lead started it (#3945)
        "title": "Old PR lead",
        "status": "idle",
        "archived": True,
        "updated_at": now - 600,
        "labels": {"omni.role": "lead"},
    }
    og.snaps["old_child"] = {
        "id": "old_child",
        "title": "old-verifier",
        "status": "idle",
        "archived": False,
        "parent_session_id": "parent_old",
        "updated_at": now - 3600,
    }
    og.sessions_rows = [og.snaps["parent_old"], og.snaps["old_child"]]

    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert [p for p in base.posted(og) if "while parent is archived" in p] == []


# --- 4. Wedged-turn detector -------------------------------------------------------------------


def test_wedged_turn_detector_escalates_running_session_with_pending_inputs_past_15m(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "w1")
    og = FullLeads(w1=[base.told("brief", 2000), base.ending("Working on fix", 1000)])
    og.snaps["w1"] = {
        "status": "running",
        "pending_inputs": [{"content": [{"text": "status update?"}]}],
    }

    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    posts = [p for p in base.posted(og) if "wedged turn" in p]
    assert len(posts) == 1
    assert "w1" in posts[0] and "1 queued input(s)" in posts[0] and "reap --force w1" in posts[0]

    # Does not re-alert on the same wedged stretch.
    og.inbox.clear()
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert [p for p in base.posted(og) if "wedged turn" in p] == []


def test_wedged_turn_detector_stays_quiet_for_fresh_pending_input_on_idle_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "w2")
    now = time.time()
    # Idle 30m, but the pending input only just arrived 30s ago -> NOT wedged yet.
    og = FullLeads(w2=[base.told("brief", 2000), base.ending("STILL WORKING: waiting on CI", 1800)])
    og.snaps["w2"] = {
        "status": "idle",
        "pending_inputs": [{"created_at": now - 30, "content": [{"text": "fresh nudge"}]}],
    }

    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert [p for p in base.posted(og) if "wedged turn" in p] == []


def test_wedged_turn_skips_in_flight_foreground_tool_call_and_detects_continuous_idle_wedge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    clock = [1_700_000_000.0]
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: clock[0])

    # 1. Running session 20m into an unanswered foreground function_call -> NOT wedged.
    registry = base.follows(tmp_path, "toolrun")
    call = {
        "type": "function_call",
        "name": "Bash",
        "arguments": "{}",
        "call_id": "c1",
        "created_at": clock[0] - 1200,
    }
    og = FullLeads(
        toolrun=[base.told("brief", 2000), base.ending("Running acceptance", 1210), call]
    )
    og.snaps["toolrun"] = {
        "status": "running",
        "pending_inputs": [{"created_at": clock[0] - 60, "content": [{"text": "status?"}]}],
    }
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert [p for p in base.posted(og) if "wedged turn" in p] == []

    # 2. Idle session with pending_inputs lacking created_at: quiet at first, escalates once
    # continuously observed >= 15m with unchanged progress.
    sub = tmp_path / "cont"
    sub.mkdir()
    reg2 = base.follows(sub, "idle_w")
    og2 = FullLeads(
        idle_w=[base.told("brief", 2000), base.ending("STILL WORKING: waiting on CI", 1800)]
    )
    og2.snaps["idle_w"] = {
        "status": "idle",
        "pending_inputs": [{"content": [{"text": "queued without timestamp"}]}],
    }
    base.supervised(og2, reg2, monkeypatch, 1, notify="cos", console=True)
    assert [p for p in base.posted(og2) if "wedged turn" in p] == []

    clock[0] += 950.0
    base.supervised(og2, reg2, monkeypatch, 2, notify="cos", console=True)
    posts = [p for p in base.posted(og2) if "wedged turn" in p]
    assert len(posts) == 1 and "idle_w" in posts[0]

    # 3. Running session whose newest function_call ALREADY has its function_call_output (>= 15m
    # ago) is NOT in flight -> MUST escalate wedged-turn.
    sub3 = tmp_path / "answered"
    sub3.mkdir()
    reg3 = base.follows(sub3, "ans_w")
    call_done = {
        "type": "function_call",
        "name": "Bash",
        "arguments": "{}",
        "call_id": "c2",
        "created_at": clock[0] - 1200,
    }
    call_out = {
        "type": "function_call_output",
        "call_id": "c2",
        "output": "ok",
        "created_at": clock[0] - 1100,
    }
    og3 = FullLeads(ans_w=[base.told("brief", 2000), call_done, call_out])
    og3.snaps["ans_w"] = {
        "status": "running",
        "pending_inputs": [{"created_at": clock[0] - 1000, "content": [{"text": "next?"}]}],
    }
    base.supervised(og3, reg3, monkeypatch, 2, notify="cos", console=True)
    posts3 = [p for p in base.posted(og3) if "wedged turn" in p]
    assert len(posts3) == 1 and "ans_w" in posts3[0]

    # 4. Open tool call hung past the 1h ceiling -> MUST still escalate wedged-turn.
    sub4 = tmp_path / "hung"
    sub4.mkdir()
    reg4 = base.follows(sub4, "hung_w")
    hung_call = {
        "type": "function_call",
        "name": "Bash",
        "arguments": "{}",
        "call_id": "c3",
        "created_at": clock[0] - 7200,
    }
    og4 = FullLeads(hung_w=[base.told("brief", 8000), hung_call])
    og4.snaps["hung_w"] = {
        "status": "running",
        "pending_inputs": [{"created_at": clock[0] - 3600, "content": [{"text": "still there?"}]}],
    }
    base.supervised(og4, reg4, monkeypatch, 2, notify="cos", console=True)
    posts4 = [p for p in base.posted(og4) if "wedged turn" in p]
    assert len(posts4) == 1 and "hung_w" in posts4[0]


# --- 5. Retry-storm & context-bloat deterministic warnings -------------------------------------


def cloud_runs(group: str, ages: list[int], status: str = "idle") -> list[dict]:
    now = time.time()
    return [
        {
            "id": f"{group}-{i}",
            "parent_session_id": "lead1",  # the registry's lead started it (#3945)
            "title": f"claude-cloud-run feat/{group} aaaa1111",
            "status": status,
            "created_at": now - age,
            "labels": {omnigent_agent.PR_LABEL: f"o/r#{group}"},
        }
        for i, age in enumerate(ages)
    ]


def run_items(*texts: str, calls: int = 4) -> list[dict]:
    """A cloud run: its tool calls (a short one's four by default), then its messages."""
    made = [{"type": "function_call", "created_at": time.time() - 100} for _ in range(calls)]
    return made + [base.ending(t, 50) for t in texts]


def storm_posts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runs: dict[str, list[dict]]
) -> tuple:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "lead1")
    og = FullLeads(
        lead1=[base.told("brief", 60), base.ending("STILL WORKING: waiting on CI", 30)],
        **{sid: items for sid, items in runs.items()},
    )
    groups = sorted({sid.rsplit("-", 1)[0] for sid in runs})
    og.sessions_rows = [
        row for g in groups for row in cloud_runs(g, [900, 600, 300, 200, 120]) if row["id"] in runs
    ]
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    return og, registry, [p for p in base.posted(og) if "retry storm" in p]


def test_short_cloud_runs_that_each_returned_a_report_raise_no_retry_storm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # a proof run is short by nature; a red result is the run working (#3944)
    # three of them red, as many as a storm takes, so a red result counted as no result would raise one
    reports = [
        "REPORT\nEXIT: 1\n14 failed",
        "REPORT\nEXIT: 0\n3196 passed",
        "REPORT\n**EXIT:** 1",
        "REPORT\nEXIT: 2\nno tests ran",
        "**REPORT**\n**EXIT:** 0",
    ]
    runs = {f"100-{i}": run_items(text) for i, text in enumerate(reports)}
    assert storm_posts(tmp_path, monkeypatch, runs)[2] == []


def test_three_cloud_runs_with_no_result_in_30m_raise_one_retry_storm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # long runs, so a tool-call ceiling brought back would miss them; the second carries a user message with an EXIT
    # line, an instruction and no report, so reading the user's messages too would miss it
    runs = {
        "99-0": run_items(
            "cloud session: https://example.invalid/s1", calls=40
        ),  # the session gave no result
        "99-1": [
            base.told("report as REPORT\nEXIT: 0", 90),
            *run_items(calls=40),
        ],  # it said nothing
        "99-2": run_items("You've hit your spend limit", calls=40),
        "100-0": run_items("REPORT\nEXIT: 0"),
        "100-1": run_items("REPORT\nEXIT: 0"),
        "100-2": run_items("REPORT\nEXIT: 0"),
    }
    og, registry, posts = storm_posts(tmp_path, monkeypatch, runs)
    assert len(posts) == 1
    assert "o/r#99" in posts[0] and "3 claude-cloud-run attempts with no result" in posts[0]
    assert "o/r#100" not in posts[0]

    # Deduped within the same 30m window.
    og.inbox.clear()
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert [p for p in base.posted(og) if "retry storm" in p] == []


def test_a_cloud_run_whose_report_says_it_never_ran_counts_toward_a_retry_storm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = {
        "99-0": run_items("REPORT\nEXIT: none (commit aaaa1111 missing: the fetch failed)"),
        "99-1": run_items("REPORT\nEXIT: none, the branch could not be fetched"),
        "99-2": run_items("working on it", "REPORT\nEXIT: none"),
        "99-3": run_items("REPORT\nEXIT: 0"),
    }
    posts = storm_posts(tmp_path, monkeypatch, runs)[2]
    assert len(posts) == 1 and "3 claude-cloud-run attempts with no result" in posts[0]


def test_an_exit_line_before_a_run_ended_without_its_report_is_no_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The launcher reads only the run's marked final report, so an exit line in an earlier progress message is no
    result when the run then stops on its spend limit."""
    runs = {f"99-{i}": run_items("EXIT: 0", "You've hit your spend limit") for i in range(3)}
    posts = storm_posts(tmp_path, monkeypatch, runs)[2]
    assert len(posts) == 1 and "3 claude-cloud-run attempts with no result" in posts[0]


def test_a_run_that_ends_on_a_question_is_no_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run that stops to ask has returned no report, even when its question quotes an exit line."""
    runs = {f"99-{i}": run_items("QUESTION\nEXIT: 0 here, or retry?") for i in range(3)}
    posts = storm_posts(tmp_path, monkeypatch, runs)[2]
    assert len(posts) == 1 and "3 claude-cloud-run attempts with no result" in posts[0]


def test_context_bloat_warns_once_when_lead_crosses_turns_or_live_context_share(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(
        tmp_path,
        "heavy",
        "full",
        "cache_read",
        "light",
        "direct_l",
        "mgr_l",
        "busy",
        "edge",
        "busy_zero",
        "own_read",
    )
    # Mark direct_l as direct in the registry so context_bloat_watch must skip it.
    reg_lines = registry.read_text().splitlines()
    reg_lines = [f"{ln}\tdirect" if ln.startswith("direct_l=") else ln for ln in reg_lines]
    registry.write_text("\n".join(reg_lines) + "\n")

    og = FullLeads(
        heavy=[base.told("brief", 600), base.ending("STILL WORKING: waiting on CI", 300)],
        full=[base.told("brief", 600), base.ending("STILL WORKING: waiting on CI", 300)],
        cache_read=[base.told("brief", 600), base.ending("STILL WORKING: waiting on CI", 300)],
        light=[base.told("brief", 600), base.ending("STILL WORKING: waiting on CI", 300)],
        direct_l=[base.told("brief", 600), base.ending("STILL WORKING: waiting on CI", 300)],
        mgr_l=[base.told("brief", 600), base.ending("STILL WORKING: waiting on CI", 300)],
        busy=[base.told("brief", 600), base.ending("STILL WORKING: waiting on CI", 300)],
        edge=[base.told("brief", 600), base.ending("STILL WORKING: waiting on CI", 300)],
        busy_zero=[base.told("brief", 600), base.ending("STILL WORKING: waiting on CI", 300)],
        own_read=[base.told("brief", 600), base.ending("STILL WORKING: waiting on CI", 300)],
    )
    og.snaps["mgr_l"] = {"labels": {"omni.role": "pm"}}

    def context(used: int, window: int = 1_000_000) -> dict:
        return {
            "labels": {
                "omnigent.last_context_tokens": str(used),
                "omnigent.last_context_window": str(window),
            }
        }

    og.snaps["full"] = context(610_000)  # 61% of the window: warns on few turns (#3995)
    og.snaps["cache_read"] = context(120_000)  # 12%, however much it read: no warning (#3995)
    og.snaps["light"] = context(50_000, 0)  # a zero window is no evidence: turns alone
    og.snaps["busy"] = context(120_000)  # 12% but 120 turns: turns still warn
    og.snaps["edge"] = context(600_000)  # exactly 60%: the share is inclusive
    og.snaps["busy_zero"] = context(50_000, 0)  # zero window, 130 turns: warns, no division
    # No telemetry row, small context, a huge cumulative read in its own payload: no warning.
    og.snaps["own_read"] = {
        **context(100_000),
        "usage": {"cache_read_input_tokens": 900_000_000},
        "cache_read_input_tokens": 900_000_000,
    }
    og.telemetry_rows = [
        {"id": "heavy", "turns": 115, "usage": {"cache_read_input_tokens": 45_000_000}},
        {"id": "full", "turns": 12, "usage": {"cache_read_input_tokens": 5_000_000}},
        {"id": "cache_read", "turns": 20, "usage": {"cache_read_input_tokens": 830_000_000}},
        {"id": "light", "turns": 25, "usage": {"cache_read_input_tokens": 5_000_000}},
        {"id": "direct_l", "turns": 150, "usage": {"cache_read_input_tokens": 60_000_000}},
        {"id": "mgr_l", "turns": 150, "usage": {"cache_read_input_tokens": 60_000_000}},
        {"id": "busy", "turns": 120, "usage": {"cache_read_input_tokens": 60_000_000}},
        {"id": "edge", "turns": 12, "usage": {"cache_read_input_tokens": 5_000_000}},
        {"id": "busy_zero", "turns": 130, "usage": {"cache_read_input_tokens": 5_000_000}},
    ]

    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    posts = [p for p in base.posted(og) if "context bloat" in p]
    assert posts
    combined = "\n".join(posts)
    assert "heavy" in combined and "115 turns" in combined  # no context labels: turns alone
    assert "full" in combined and "0.6M of 1.0M context, 61%" in combined
    assert "busy t-busy: context bloat (120 turns)" in combined  # small share, many turns
    assert "edge" in combined and "0.6M of 1.0M context, 60%" in combined
    assert "busy_zero t-busy_zero: context bloat (130 turns)" in combined
    assert "own_read" not in combined
    assert "cache-read" not in combined and "cache_read" not in combined
    assert "light" not in combined
    assert "direct_l" not in combined
    assert "mgr_l" not in combined
    assert og.telemetry_calls == 1

    # Does not repeat on subsequent polls.
    og.inbox.clear()
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert [p for p in base.posted(og) if "context bloat" in p] == []


def test_context_bloat_ignores_single_turn_with_100_messages_and_spawn_tree_usage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "one_turn", "tree_heavy")
    many_msgs = [base.ending(f"step {i}", 600 - i * 0.01) for i in range(99)]
    og = FullLeads(
        one_turn=[
            base.told("brief", 900),
            *many_msgs,
            base.ending("STILL WORKING: waiting on CI", 300),
        ],
        tree_heavy=[
            base.told("brief", 900),
            *many_msgs[:24],
            base.ending("STILL WORKING: waiting on CI", 300),
        ],
    )
    # Whole spawn-tree usage_by_model includes children's 45M reads; own session is small.
    og.usage_by_sid["tree_heavy"] = {
        "usage_by_model": {"m": {"cache_read_input_tokens": 45_000_000}}
    }
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert [p for p in base.posted(og) if "context bloat" in p] == []


def test_route_rules_are_deterministic_for_all_new_3697_kinds() -> None:
    def no_ask() -> tuple[str, str]:
        pytest.fail("deterministic rule must not invoke small model")

    assert omnigent_agent.route({"kind": "dead-runner", "line": ""}, no_ask)[:2] == ("rule", "act")
    assert omnigent_agent.route({"kind": "host-wait-clear", "line": ""}, no_ask)[:2] == (
        "rule",
        "tell",
    )
    assert omnigent_agent.route({"kind": "archived-parent-child-done", "line": ""}, no_ask)[:2] == (
        "rule",
        "act",
    )
    assert omnigent_agent.route({"kind": "wedged-turn", "line": ""}, no_ask)[:2] == ("rule", "act")
    assert omnigent_agent.route({"kind": "retry-storm", "line": ""}, no_ask)[:2] == ("rule", "act")
    assert omnigent_agent.route({"kind": "context-bloat", "line": ""}, no_ask)[:2] == (
        "rule",
        "act",
    )


# --- 4b. Wedged-turn post is made from a re-read (#4773) ---------------------------------------


class Rereads(FullLeads):
    """A running lead with one queued input and 15+ minutes of silent history; ``after`` changes
    what its second ``info``/``items`` read shows."""

    def __init__(self, after: str, **histories: list[dict]) -> None:
        super().__init__(**histories)
        self.after, self.info_reads, self.item_reads = after, {}, {}

    def info(self, sid: str) -> dict:
        n = self.info_reads[sid] = self.info_reads.get(sid, 0) + 1
        info = super().info(sid)
        if n > 1 and self.after == "drained":
            info["pending_inputs"] = []
        if self.after == "activity":
            info["last_activity_at"] = time.time() - 3  # busy on both reads: a call in flight
        if n > 1 and self.after == "info_error":
            raise omnigent_agent.Gone("timeout")
        return info

    def items(self, sid: str) -> list[dict]:
        n = self.item_reads[sid] = self.item_reads.get(sid, 0) + 1
        items = list(super().items(sid))
        if n > 1 and self.after == "items_error":
            raise omnigent_agent.Gone("timeout")
        if n > 1 and self.after == "resumed":
            items.append(base.ending("carried on", 0))
        return items


@pytest.mark.parametrize(
    ("after", "posts"),
    [
        ("nothing", 1),  # a real wedge: the re-read shows the same silence
        ("resumed", 0),  # a foreground call returned since the poll
        ("activity", 0),  # the session shows activity its history does not yet
        ("drained", 0),  # the queued input was taken
        ("info_error", 0),  # an unreadable session is never posted from the stale snapshot
        ("items_error", 0),
    ],
)
def test_wedged_turn_is_posted_from_a_re_read(
    after: str, posts: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "w1")
    og = Rereads(after, w1=[base.told("brief", 2000), base.ending("Working on fix", 1000)])
    og.snaps["w1"] = {
        "status": "running",
        "pending_inputs": [{"content": [{"text": "status update?"}]}],
    }
    base.supervised(og, registry, monkeypatch, 1, notify="cos", console=True)
    assert len([p for p in base.posted(og) if "wedged turn" in p]) == posts
    assert og.info_reads["w1"] >= 2  # the re-read happened
