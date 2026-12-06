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
        self.host_id = "local-host"

    def children(self, sid: str) -> list[str]:
        return list(self.children_map.get(sid, []))

    def archive(self, sid: str) -> None:
        self.archived.append(sid)
        self.snaps.setdefault(sid, {})["archived"] = True

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        if method == "GET" and path.startswith("/v1/sessions?"):
            return {"data": list(self.sessions_rows), "has_more": False}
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


# --- 5. Retry-storm & context-bloat deterministic warnings -------------------------------------


def test_retry_storm_warns_on_three_short_cloud_runs_in_30m_and_ignores_long_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "lead1")
    now = time.time()
    short_calls = [{"type": "function_call", "created_at": now - 100} for _ in range(4)]
    long_calls = [{"type": "function_call", "created_at": now - 100} for _ in range(15)]
    og = FullLeads(
        lead1=[base.told("brief", 60), base.ending("STILL WORKING: waiting on CI", 30)],
        cr1=short_calls,
        cr2=short_calls,
        cr3=short_calls,
        ok1=long_calls,
        ok2=long_calls,
        ok3=long_calls,
    )
    og.sessions_rows = [
        {
            "id": "cr1",
            "title": "claude-cloud-run feat/pr-99 aaaa1111",
            "status": "failed",
            "created_at": now - 900,
            "labels": {omnigent_agent.PR_LABEL: "o/r#99"},
        },
        {
            "id": "cr2",
            "title": "claude-cloud-run feat/pr-99 aaaa1111",
            "status": "failed",
            "created_at": now - 600,
            "labels": {omnigent_agent.PR_LABEL: "o/r#99"},
        },
        {
            "id": "cr3",
            "title": "claude-cloud-run feat/pr-99 aaaa1111",
            "status": "idle",
            "created_at": now - 120,
            "labels": {omnigent_agent.PR_LABEL: "o/r#99"},
        },
        {
            "id": "ok1",
            "title": "claude-cloud-run feat/pr-100 bbbb2222",
            "status": "idle",
            "created_at": now - 900,
            "labels": {omnigent_agent.PR_LABEL: "o/r#100"},
        },
        {
            "id": "ok2",
            "title": "claude-cloud-run feat/pr-100 bbbb2222",
            "status": "idle",
            "created_at": now - 600,
            "labels": {omnigent_agent.PR_LABEL: "o/r#100"},
        },
        {
            "id": "ok3",
            "title": "claude-cloud-run feat/pr-100 bbbb2222",
            "status": "idle",
            "created_at": now - 120,
            "labels": {omnigent_agent.PR_LABEL: "o/r#100"},
        },
    ]

    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    posts = [p for p in base.posted(og) if "retry storm" in p]
    assert len(posts) == 1
    assert "o/r#99" in posts[0] and "3 short claude-cloud-run attempts" in posts[0]
    assert "o/r#100" not in posts[0]

    # Deduped within the same 30m window.
    og.inbox.clear()
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert [p for p in base.posted(og) if "retry storm" in p] == []


def test_context_bloat_warns_once_when_lead_crosses_turns_or_cache_read_threshold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "heavy", "light")
    og = FullLeads(
        heavy=[base.told("brief", 600), base.ending("STILL WORKING: waiting on CI", 300)],
        light=[base.told("brief", 600), base.ending("STILL WORKING: waiting on CI", 300)],
    )
    og.snaps["heavy"] = {
        "turn_count": 115,
        "usage_by_model": {"m": {"cache_read_input_tokens": 45_000_000}},
    }
    og.snaps["light"] = {
        "turn_count": 25,
        "usage_by_model": {"m": {"cache_read_input_tokens": 5_000_000}},
    }

    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    posts = [p for p in base.posted(og) if "context bloat" in p]
    assert len(posts) == 1
    assert "heavy" in posts[0] and "115 turns" in posts[0] and "45.0M cache-read tokens" in posts[0]
    assert "light" not in posts[0]

    # Does not repeat on subsequent polls.
    og.inbox.clear()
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
