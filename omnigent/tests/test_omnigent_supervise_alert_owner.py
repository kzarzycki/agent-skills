"""#3945: two supervisors on one account each list every session, so the account-wide watches (retry storms,
start failures, a child finishing under an archived lead) alert only in the supervisor whose registry holds the
session's lead."""

import time
from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401
from test_omnigent_supervise_3697 import FullLeads

omnigent_agent = base.omnigent_agent

SHORT = [{"type": "function_call", "created_at": time.time() - 100} for _ in range(4)]


def run(sid: str, parent: str, age: float) -> dict:
    return {
        "id": sid,
        "title": "claude-cloud-run feat/pr-99 aaaa1111",
        "status": "idle",
        "parent_session_id": parent,
        "created_at": time.time() - age,
        "labels": {omnigent_agent.PR_LABEL: "o/r#99"},
    }


def failed(sid: str, parent: str, ago: float) -> dict:
    at = time.time() - ago
    return {
        "id": sid,
        "title": f"worker {sid}",
        "status": "failed",
        "host_id": "h1",
        "parent_session_id": parent,
        "created_at": at,
        "updated_at": at,
        "labels": {
            "omnigent.last_task_error_code": "native_terminal_start_failed",
            "omnigent.last_task_error_message": f"terminal failed to start: {sid}",
        },
    }


def fleet(rows: list[dict]) -> FullLeads:
    leads = {
        s: [base.told("brief", 60), base.ending("STILL WORKING: waiting on CI", 30)]
        for s in ("lead1", "lead2")
    }
    og = FullLeads(**leads, **{r["id"]: SHORT for r in rows})
    og.hosts = lambda: {"h1": "studio"}  # type: ignore[method-assign]
    og.sessions_rows = [{"id": "worker1", "status": "idle", "parent_session_id": "lead1"}, *rows]
    return og


def alerts(og: FullLeads, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lead: str) -> list[str]:
    """What the supervisor of a registry that follows only ``lead`` posts to its coordinator."""
    (tmp_path / lead).mkdir(parents=True)
    registry = base.follows(tmp_path / lead, lead)
    og.inbox.clear()
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    return [
        p
        for p in base.posted(og)
        if "retry storm" in p or "start failures" in p or "while parent" in p
    ]


@pytest.fixture(autouse=True)
def now_posts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)


def test_a_storm_on_one_leads_runs_alerts_only_in_that_leads_supervisor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The runs are a worker's, one level below the lead: the parent chain decides, not the run's own parent."""
    og = fleet([run("cr1", "worker1", 900), run("cr2", "worker1", 600), run("cr3", "lead1", 120)])

    [storm] = alerts(og, tmp_path, monkeypatch, "lead1")
    assert "retry storm on o/r#99: 3 claude-cloud-run attempts with no result" in storm
    assert alerts(og, tmp_path, monkeypatch, "lead2") == []


def test_start_failures_no_registry_holds_alert_in_neither(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sessions with no parent, or a parent the listing lacks, are held by nobody; two of lead1's alert in its own."""
    og = fleet([failed("s1", "", 600), failed("s2", "gone", 300), failed("s3", "elsewhere", 120)])

    assert alerts(og, tmp_path, monkeypatch, "lead1") == []
    assert alerts(og, tmp_path, monkeypatch, "lead2") == []

    og.sessions_rows += [failed("s4", "worker1", 90), failed("s5", "lead1", 60)]
    [alarm] = alerts(og, tmp_path / "again", monkeypatch, "lead1")
    assert "2 sessions failed to start" in alarm and "(s4, s5)" in alarm
    assert alerts(og, tmp_path / "again", monkeypatch, "lead2") == []


def test_a_lead_on_a_leads_registry_its_line_names_is_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A coordinator's line names its own ``leads=`` registry: a run of a lead on that one is this supervisor's."""
    og = fleet([run("cr1", "sub", 900), run("cr2", "sub", 600), run("cr3", "sub", 120)])
    (tmp_path / "sub.registry").write_text(f"sub={tmp_path / 'sub.md'}\tfollow\n")
    registry = tmp_path / "registry"
    registry.write_text(
        f"lead1={tmp_path / 'lead1.md'}\tfollow\tleads={tmp_path / 'sub.registry'}\n"
    )

    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    assert [p for p in base.posted(og) if "retry storm on o/r#99" in p]


def test_a_lead_followed_until_archived_still_holds_its_children(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The registry drops an archived lead's line, but the supervisor followed it: a child that finishes after
    the drop is still this supervisor's to raise."""
    now = time.time()
    og = fleet([])
    og.histories["child1"] = [base.told("verify PR", 300), base.ending("DONE: SATISFIED yes", 5)]
    og.snaps["parent1"] = {
        "id": "parent1",
        "title": "PR #42 lead",
        "status": "idle",
        "archived": True,
        "updated_at": now - 120,
    }
    og.snaps["child1"] = {
        "id": "child1",
        "title": "pr42-verifier",
        "status": "idle",
        "parent_session_id": "parent1",
        "updated_at": now - 5,
    }
    registry = base.follows(tmp_path, "lead1", "parent1")
    base.supervised(
        og, registry, monkeypatch, 2, notify="cos", console=True
    )  # sees parent1 archived

    base.follows(tmp_path, "lead1")
    og.sessions_rows += [og.snaps["parent1"], og.snaps["child1"]]
    og.inbox.clear()
    base.supervised(og, registry, monkeypatch, 2, notify="cos", console=True)
    [post] = [p for p in base.posted(og) if "while parent is archived" in p]
    assert "child1" in post and "relay --unarchive parent1" in post


def test_the_coordinators_own_runs_alert_in_its_supervisor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run the ``--notify`` coordinator starts itself, with no lead between, is its own supervisor's."""
    og = fleet([run("cr1", "cos", 900), run("cr2", "cos", 600), run("cr3", "cos", 120)])

    [storm] = alerts(og, tmp_path, monkeypatch, "lead1")
    assert "retry storm on o/r#99" in storm
