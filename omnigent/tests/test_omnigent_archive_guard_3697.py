"""#3697: deterministic supervisor detection & recovery for dead runners, free host-lock waits,
active-lead archive guard + archived-parent child finish, wedged queued turns, retry storms,
and lead context bloat."""

import time
from pathlib import Path

import test_omnigent_agent as base
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    no_sleep,
)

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


# --- 2. Unwatched host/lock wait detection -----------------------------------------------------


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


# --- 4. Wedged-turn detector -------------------------------------------------------------------


# --- 5. Retry-storm & context-bloat deterministic warnings -------------------------------------


# --- 4b. Wedged-turn post is made from a re-read (#4773) ---------------------------------------
