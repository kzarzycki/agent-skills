"""Tests for the stateless forge-driven GitHub Intake & Event Dispatcher (Seam 3, #4327)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
_spec = importlib.util.spec_from_file_location(
    "intake_dispatcher", SCRIPTS / "intake_dispatcher.py"
)
assert _spec and _spec.loader
disp = importlib.util.module_from_spec(_spec)
sys.modules["intake_dispatcher"] = disp
_spec.loader.exec_module(disp)


def _issue(
    number: int,
    *,
    title: str = "Issue",
    labels: list[str] | None = None,
    comments: list[str] | None = None,
    sub_total: int = 0,
    session_field: str | None = None,
) -> dict[str, Any]:
    return {
        "number": number,
        "title": title,
        "url": f"https://github.com/org/repo/issues/{number}",
        "updated_at": "2026-12-15T00:00:00Z",
        "body": "",
        "labels": list(labels or []),
        "assignees": [],
        "comments": [{"body": b, "created_at": "2026-12-15T00:00:00Z"} for b in (comments or [])],
        "sub_issues": {"total": sub_total, "completed": 0},
        "session_field": session_field,
    }


def _pr(
    number: int,
    *,
    title: str = "PR",
    body: str = "",
    labels: list[str] | None = None,
    closing_issues: list[int] | None = None,
    comments: list[str] | None = None,
    head_sha: str = "000000000001",
    checks: list[dict[str, Any]] | None = None,
    rollup_state: str = "",
    is_draft: bool = False,
) -> dict[str, Any]:
    return {
        "number": number,
        "title": title,
        "url": f"https://github.com/org/repo/pull/{number}",
        "is_draft": is_draft,
        "updated_at": "2026-12-15T00:00:00Z",
        "head_ref": f"feat/pr-{number}",
        "head_sha": head_sha,
        "body": body,
        "labels": list(labels or []),
        "closing_issues": list(closing_issues or []),
        "comments": [{"body": b, "created_at": "2026-12-15T00:00:00Z"} for b in (comments or [])],
        "rollup_state": rollup_state,
        "checks": list(checks or []),
    }


def test_intake_selects_unclaimed_bugs_and_skips_excluded() -> None:
    sid_live = "11111111111111111111111111111111"
    sid_idle = "22222222222222222222222222222222"
    sid_archived = "33333333333333333333333333333333"
    sid_released = "44444444444444444444444444444444"
    sid_unknown = "55555555555555555555555555555555"

    snapshot = {
        "issues": [
            _issue(1, title="Fresh bug", labels=["kind:bug"]),
            _issue(2, title="Epic bug by label", labels=["kind:bug", "epic"]),
            _issue(3, title="Epic bug by sub-issues", labels=["kind:bug"], sub_total=2),
            _issue(4, title="Needs owner bug", labels=["kind:bug", "needs-owner"]),
            _issue(5, title="Held bug", labels=["kind:bug", "loop:hold"]),
            _issue(6, title="Bug with open PR", labels=["kind:bug"]),
            _issue(
                7,
                title="Bug actively claimed (running)",
                labels=["kind:bug"],
                comments=[f"Assigned: @dev\nSession: https://srv.example/c/{sid_live}"],
            ),
            _issue(
                8,
                title="Bug actively claimed via field (idle)",
                labels=["kind:bug"],
                session_field=f"https://srv.example/c/{sid_idle}",
            ),
            _issue(
                9,
                title="Bug whose claim session was archived",
                labels=["kind:bug"],
                comments=[f"Assigned: @dev\nSession: https://srv.example/c/{sid_archived}"],
            ),
            _issue(
                10,
                title="Bug claimed then released",
                labels=["kind:bug"],
                comments=[
                    f"Assigned: @dev\nSession: https://srv.example/c/{sid_released}",
                    "Released: @dev",
                ],
            ),
            _issue(
                11,
                title="Bug whose claim session is unreadable (fail-closed)",
                labels=["kind:bug"],
                comments=[f"Assigned: @dev\nSession: https://srv.example/c/{sid_unknown}"],
            ),
        ],
        "pull_requests": [
            _pr(100, title="Fix #6", closing_issues=[6]),
        ],
    }

    adapter = disp.StaticRuntimeAdapter(
        {
            sid_live: "running",
            sid_idle: "idle",
            sid_archived: "archived",
            sid_released: "running",
            # sid_unknown intentionally absent -> returns "unknown"
        }
    )
    report = disp.sweep(
        ["org/repo"],
        fetch=lambda _r: snapshot,
        adapter=adapter,
        cli_routes={"org/repo": "pm-sess"},
        now=1000.0,
    )

    by_item = {d["item"]: d for d in report["decisions"]}
    assert by_item["issue#1"]["action"] == "dispatch"
    assert by_item["issue#1"]["kind"] == "unclaimed-bug"
    assert by_item["issue#1"]["target_session"] == "pm-sess"
    assert by_item["issue#1"]["delivery"] == "queue_on_idle"

    assert by_item["issue#2"]["action"] == "skip"
    assert by_item["issue#2"]["reason"] == "epic_container"
    assert by_item["issue#3"]["action"] == "skip"
    assert by_item["issue#3"]["reason"] == "epic_container"
    assert by_item["issue#4"]["action"] == "skip"
    assert "needs-owner" in by_item["issue#4"]["reason"]
    assert by_item["issue#5"]["action"] == "skip"
    assert "loop:hold" in by_item["issue#5"]["reason"]
    assert by_item["issue#6"]["action"] == "skip"
    assert by_item["issue#6"]["reason"] == "open_pr_linked"
    assert by_item["issue#7"]["action"] == "skip"
    assert by_item["issue#7"]["reason"] == "active_session_claim:running"
    assert by_item["issue#8"]["action"] == "skip"
    assert by_item["issue#8"]["reason"] == "active_session_claim:idle"
    assert by_item["issue#11"]["action"] == "skip"
    assert by_item["issue#11"]["reason"] == "active_session_claim:unknown"

    # Archived and released claims are eligible for intake again
    assert by_item["issue#9"]["action"] == "dispatch"
    assert by_item["issue#10"]["action"] == "dispatch"
    assert len(adapter.sent) == 3


def test_intake_selects_approved_specs_and_skips_epics() -> None:
    sid_live = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    snapshot = {
        "issues": [
            _issue(20, title="Ready spec", labels=["kind:enhancement", "approved:spec"]),
            _issue(21, title="Bug + approved spec", labels=["kind:bug", "approved:spec"]),
            _issue(22, title="Epic container label", labels=["approved:spec", "epic"]),
            _issue(23, title="Epic container sub-issues", labels=["approved:spec"], sub_total=3),
            _issue(24, title="Spec with open PR", labels=["approved:spec"]),
            _issue(
                25,
                title="Spec with active session claim",
                labels=["approved:spec"],
                comments=[f"Handover: @dev\nSession: https://srv.example/c/{sid_live}"],
            ),
        ],
        "pull_requests": [
            _pr(200, title="Implement feature", body="Closes #24"),
        ],
    }

    adapter = disp.StaticRuntimeAdapter({sid_live: "running"})
    report = disp.sweep(
        ["org/repo"],
        fetch=lambda _r: snapshot,
        adapter=adapter,
        cos_session="cos-sess",
        now=1000.0,
    )

    by_item = {d["item"]: d for d in report["decisions"]}
    assert by_item["issue#20"]["action"] == "dispatch"
    assert by_item["issue#20"]["kind"] == "approved-spec"
    assert by_item["issue#20"]["target_session"] == "cos-sess"
    assert by_item["issue#20"]["target_role"] == "cos"

    # Issue carrying both kind:bug and approved:spec emits ONE approved-spec event
    assert by_item["issue#21"]["action"] == "dispatch"
    assert by_item["issue#21"]["kind"] == "approved-spec"
    assert [d["item"] for d in report["decisions"]].count("issue#21") == 1

    assert by_item["issue#22"]["action"] == "skip"
    assert by_item["issue#22"]["reason"] == "epic_container"
    assert by_item["issue#23"]["action"] == "skip"
    assert by_item["issue#23"]["reason"] == "epic_container"
    assert by_item["issue#24"]["action"] == "skip"
    assert by_item["issue#24"]["reason"] == "open_pr_linked"
    assert by_item["issue#25"]["action"] == "skip"
    assert by_item["issue#25"]["reason"] == "active_session_claim:running"


def test_stalled_pr_routing_by_session_status() -> None:
    sid_idle = "10101010101010101010101010101010"
    sid_stopped = "20202020202020202020202020202020"
    sid_running = "30303030303030303030303030303030"
    sid_archived = "40404040404040404040404040404040"
    sid_unknown = "50505050505050505050505050505050"

    snapshot = {
        "issues": [],
        "pull_requests": [
            # Idle owner with loop:dequeued -> routes directly to owning Lead via queue_on_idle
            _pr(
                301,
                title="Dequeued PR",
                labels=["loop:dequeued"],
                body=f"Impl: agy/model · Session: https://srv.example/c/{sid_idle}",
                head_sha="sha301",
                is_draft=True,
            ),
            # Stopped owner with failing check -> routes directly to owning Lead
            _pr(
                302,
                title="Failing check PR",
                comments=[f"Owner: lead\nSession: https://srv.example/c/{sid_stopped}"],
                head_sha="sha302",
                checks=[{"name": "qualify", "status": "COMPLETED", "conclusion": "FAILURE"}],
            ),
            # Running owner -> skipped
            _pr(
                303,
                title="Active owner PR",
                labels=["loop:dequeued"],
                body=f"Impl: agy/model · Session: https://srv.example/c/{sid_running}",
                head_sha="sha303",
            ),
            # Archived owner -> falls back to repo PM
            _pr(
                304,
                title="Archived owner PR",
                labels=["loop:dequeued"],
                body=f"Impl: agy/model · Session: https://srv.example/c/{sid_archived}",
                head_sha="sha304",
            ),
            # No owner -> falls back to repo PM
            _pr(
                305,
                title="Unowned failing PR",
                head_sha="sha305",
                rollup_state="FAILURE",
            ),
            # Held PR -> skipped
            _pr(
                306,
                title="Held PR",
                labels=["loop:dequeued", "loop:hold"],
                body=f"Impl: agy/model · Session: https://srv.example/c/{sid_idle}",
                head_sha="sha306",
            ),
            # Unreadable owner status -> skipped fail-closed
            _pr(
                307,
                title="Unknown owner PR",
                labels=["loop:dequeued"],
                body=f"Impl: agy/model · Session: https://srv.example/c/{sid_unknown}",
                head_sha="sha307",
            ),
            # Green PR -> ignored
            _pr(
                308,
                title="Healthy PR",
                head_sha="sha308",
                checks=[{"name": "qualify", "status": "COMPLETED", "conclusion": "SUCCESS"}],
            ),
        ],
    }

    adapter = disp.StaticRuntimeAdapter(
        {
            sid_idle: "idle",
            sid_stopped: "stopped",
            sid_running: "running",
            sid_archived: "archived",
        }
    )
    managers = [
        {"scope": ["org/repo"], "registry": "r.registry", "board": "b.md", "session": "pm-repo"}
    ]
    report = disp.sweep(
        ["org/repo"],
        fetch=lambda _r: snapshot,
        adapter=adapter,
        managers=managers,
        cos_session="cos-fallback",
        now=2000.0,
    )

    by_item = {d["item"]: d for d in report["decisions"]}
    assert "pr#308" not in by_item

    assert by_item["pr#301"]["action"] == "dispatch"
    assert by_item["pr#301"]["target_session"] == sid_idle
    assert by_item["pr#301"]["target_role"] == "lead"
    assert by_item["pr#301"]["delivery"] == "queue_on_idle"

    assert by_item["pr#302"]["action"] == "dispatch"
    assert by_item["pr#302"]["target_session"] == sid_stopped
    assert by_item["pr#302"]["target_role"] == "lead"

    assert by_item["pr#303"]["action"] == "skip"
    assert by_item["pr#303"]["reason"] == "owning_session_running"

    assert by_item["pr#304"]["action"] == "dispatch"
    assert by_item["pr#304"]["target_session"] == "pm-repo"
    assert by_item["pr#304"]["target_role"] == "pm"

    assert by_item["pr#305"]["action"] == "dispatch"
    assert by_item["pr#305"]["target_session"] == "pm-repo"
    assert by_item["pr#305"]["target_role"] == "pm"

    assert by_item["pr#306"]["action"] == "skip"
    assert "loop:hold" in by_item["pr#306"]["reason"]

    assert by_item["pr#307"]["action"] == "skip"
    assert by_item["pr#307"]["reason"] == "owning_session_unreadable"

    assert all(msg["delivery"] == "queue_on_idle" for msg in adapter.sent)
    assert [msg["session_id"] for msg in adapter.sent] == [
        sid_idle,
        sid_stopped,
        "pm-repo",
        "pm-repo",
    ]


def test_dedupe_cooldown_and_bootstrap_restart(tmp_path: Path) -> None:
    state_file = tmp_path / "intake.state.json"
    sid_idle = "abababababababababababababababab"
    snap_v1 = {
        "issues": [_issue(40, title="Old bug", labels=["kind:bug"])],
        "pull_requests": [
            _pr(
                401,
                title="Stalled PR",
                head_sha="sha-v1",
                body=f"Impl: agy/m · Session: https://srv.example/c/{sid_idle}",
                checks=[{"name": "qualify", "status": "COMPLETED", "conclusion": "FAILURE"}],
            )
        ],
    }
    adapter = disp.StaticRuntimeAdapter({sid_idle: "idle"})

    # 1. Bootstrap seeds state without sending anything (restart safety)
    boot = disp.sweep(
        ["org/repo"],
        fetch=lambda _r: snap_v1,
        adapter=adapter,
        cos_session="cos-1",
        state_file=state_file,
        now=1000.0,
        cooldown_seconds=600.0,
        bootstrap=True,
    )
    assert adapter.sent == []
    assert {d["action"] for d in boot["decisions"]} == {"bootstrapped"}
    assert state_file.is_file()

    # 2. Subsequent live sweep with unchanged state sends nothing (even past cooldown, bootstrapped stays suppressed)
    second = disp.sweep(
        ["org/repo"],
        fetch=lambda _r: snap_v1,
        adapter=adapter,
        cos_session="cos-1",
        state_file=state_file,
        now=5000.0,
        cooldown_seconds=600.0,
    )
    assert adapter.sent == []
    assert {d["action"] for d in second["decisions"]} == {"deduped"}

    # 3. Mutating state (PR pushes a new failing head SHA + new bug #41 arrives) dispatches immediately
    snap_v2 = {
        "issues": [
            _issue(40, title="Old bug", labels=["kind:bug"]),
            _issue(41, title="New bug", labels=["kind:bug"]),
        ],
        "pull_requests": [
            _pr(
                401,
                title="Stalled PR",
                head_sha="sha-v2",
                body=f"Impl: agy/m · Session: https://srv.example/c/{sid_idle}",
                checks=[{"name": "qualify", "status": "COMPLETED", "conclusion": "FAILURE"}],
            )
        ],
    }
    third = disp.sweep(
        ["org/repo"],
        fetch=lambda _r: snap_v2,
        adapter=adapter,
        cos_session="cos-1",
        state_file=state_file,
        now=5010.0,
        cooldown_seconds=600.0,
    )
    by_item = {d["item"]: d for d in third["decisions"]}
    assert by_item["issue#40"]["action"] == "deduped"
    assert by_item["issue#41"]["action"] == "dispatch"
    assert by_item["pr#401"]["action"] == "dispatch"
    assert len(adapter.sent) == 2

    # 4. Immediate repeat within cooldown suppresses #41 and #401
    fourth = disp.sweep(
        ["org/repo"],
        fetch=lambda _r: snap_v2,
        adapter=adapter,
        cos_session="cos-1",
        state_file=state_file,
        now=5200.0,
        cooldown_seconds=600.0,
    )
    assert {d["action"] for d in fourth["decisions"]} == {"deduped"}
    assert len(adapter.sent) == 2

    # 5. Past cooldown window, live-dispatched items (#41, #401) may re-alert while bootstrapped #40 stays suppressed
    fifth = disp.sweep(
        ["org/repo"],
        fetch=lambda _r: snap_v2,
        adapter=adapter,
        cos_session="cos-1",
        state_file=state_file,
        now=5700.0,
        cooldown_seconds=600.0,
    )
    by_item_5 = {d["item"]: d for d in fifth["decisions"]}
    assert by_item_5["issue#40"]["action"] == "deduped"
    assert by_item_5["issue#41"]["action"] == "dispatch"
    assert by_item_5["pr#401"]["action"] == "dispatch"
    assert len(adapter.sent) == 4


def test_swappable_runtime_adapter_and_omnigent_delivery() -> None:
    # 1. Custom non-Omnigent adapter satisfies the Seam 2 RuntimeAdapter protocol
    class CustomAdapter:
        def __init__(self) -> None:
            self.calls: list[tuple[str, Any]] = []

        def status(self, session_id: str) -> disp.SessionStatus:
            self.calls.append(("status", session_id))
            return disp.SessionStatus(session_id=session_id, state="idle")

        def send(
            self, session_id: str, message: str, *, delivery: str = "queue_on_idle"
        ) -> disp.DispatchResult:
            self.calls.append(("send", (session_id, delivery, message)))
            return disp.DispatchResult(ok=True, action="send", target=session_id, delivery=delivery)

        def spawn(
            self, repo: str, title: str, brief: str, *, role: str | None = None
        ) -> disp.DispatchResult:
            self.calls.append(("spawn", (repo, title, role)))
            return disp.DispatchResult(ok=True, action="spawn", target=repo)

    custom = CustomAdapter()
    assert isinstance(custom, disp.RuntimeAdapter)
    snap = {"issues": [_issue(50, title="Bug", labels=["kind:bug"])], "pull_requests": []}
    rep = disp.sweep(
        ["org/repo"],
        fetch=lambda _r: snap,
        adapter=custom,
        cos_session="custom-pm",
        now=100.0,
    )
    assert rep["summary"] == {"dispatch": 1}
    assert custom.calls[0][0] == "send"
    assert custom.calls[0][1][:2] == ("custom-pm", "queue_on_idle")

    # 2. OmnigentRuntimeAdapter sends delivery="queue_on_idle" in event data and maps statuses accurately
    http_log: list[tuple[str, str, dict[str, Any] | None]] = []

    def fake_http(
        method: str, path: str, body: dict[str, Any] | None
    ) -> tuple[int, dict[str, Any]]:
        http_log.append((method, path, body))
        if method == "GET" and path.endswith("/sess-idle"):
            return 200, {
                "id": "sess-idle",
                "status": "idle",
                "archived": False,
                "runner_online": True,
            }
        if method == "GET" and path.endswith("/sess-gone"):
            return 404, {"error": "not found"}
        if method == "POST" and path.endswith("/events"):
            return 200, {"queued": True}
        if method == "POST" and path == "/v1/sessions":
            return 201, {"id": "new-sess-1"}
        return 500, {"error": "unexpected"}

    og_adapter = disp.OmnigentRuntimeAdapter(
        "https://example.invalid", token="tok", http_call=fake_http
    )
    assert isinstance(og_adapter, disp.RuntimeAdapter)
    assert og_adapter.status("sess-idle").state == "idle"
    assert og_adapter.status("sess-gone").state == "missing"

    res = og_adapter.send("sess-idle", "hello intake", delivery="queue_on_idle")
    assert res.ok and res.delivery == "queue_on_idle"
    post_method, post_path, post_body = http_log[-1]
    assert (post_method, post_path) == ("POST", "/v1/sessions/sess-idle/events")
    assert post_body is not None
    assert post_body["type"] == "message"
    assert post_body["data"]["delivery"] == "queue_on_idle"
    assert post_body["data"]["content"] == [{"type": "input_text", "text": "hello intake"}]

    spawn_res = og_adapter.spawn("org/repo", "Lead: #50", "Fix bug #50", role="lead")
    assert spawn_res.ok and spawn_res.target == "new-sess-1"


def test_cli_dry_run_json_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sid_idle = "dddddddddddddddddddddddddddddddd"
    snap_path = tmp_path / "snapshot.json"
    snap_path.write_text(
        json.dumps(
            {
                "org/alpha": {
                    "issues": [
                        _issue(70, title="New crash", labels=["kind:bug"]),
                        _issue(71, title="Epic parent", labels=["approved:spec", "epic"]),
                    ],
                    "pull_requests": [
                        _pr(
                            700,
                            title="Dequeued PR",
                            labels=["loop:dequeued"],
                            body=f"Impl: agy/m · Session: https://srv.example/c/{sid_idle}",
                            head_sha="000000000700",
                        )
                    ],
                }
            }
        )
    )
    status_path = tmp_path / "statuses.json"
    status_path.write_text(json.dumps({sid_idle: "idle"}))
    state_file = tmp_path / "dedupe.json"

    rc = disp.main(
        [
            "--home",
            str(tmp_path),
            "--repo",
            "org/alpha",
            "--route",
            "org/alpha=pm-alpha",
            "--snapshot-json",
            str(snap_path),
            "--session-status-json",
            str(status_path),
            "--state-file",
            str(state_file),
            "--dry-run",
            "--json",
        ]
    )
    assert rc == 0
    assert not state_file.exists()  # dry-run writes no state file

    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True
    assert out["repos"] == ["org/alpha"]
    assert out["errors"] == []
    assert out["summary"] == {"dry_run": 2, "skip": 1}

    by_item = {d["item"]: d for d in out["decisions"]}
    assert by_item["issue#70"]["action"] == "dry_run"
    assert by_item["issue#70"]["target_session"] == "pm-alpha"
    assert by_item["issue#70"]["delivery"] == "queue_on_idle"
    assert by_item["issue#71"]["action"] == "skip"
    assert by_item["issue#71"]["reason"] == "epic_container"
    assert by_item["pr#700"]["action"] == "dry_run"
    assert by_item["pr#700"]["target_session"] == sid_idle
    assert by_item["pr#700"]["target_role"] == "lead"


def test_normalize_graphql_repo_handles_check_runs_and_status_contexts() -> None:
    raw = {
        "pullRequests": {
            "pageInfo": {"hasNextPage": False},
            "nodes": [
                {
                    "number": 12,
                    "title": "GraphQL PR",
                    "url": "https://github.com/org/repo/pull/12",
                    "isDraft": False,
                    "updatedAt": "2026-12-15T01:00:00Z",
                    "headRefName": "fix/12",
                    "headRefOid": "cafebabe",
                    "body": "Closes #5",
                    "labels": {"nodes": [{"name": "loop:dequeued"}]},
                    "closingIssuesReferences": {"nodes": [{"number": 5}]},
                    "comments": {"nodes": []},
                    "commits": {
                        "nodes": [
                            {
                                "commit": {
                                    "oid": "cafebabe",
                                    "statusCheckRollup": {
                                        "state": "FAILURE",
                                        "contexts": {
                                            "nodes": [
                                                {
                                                    "__typename": "CheckRun",
                                                    "name": "qualify",
                                                    "status": "COMPLETED",
                                                    "conclusion": "FAILURE",
                                                },
                                                {
                                                    "__typename": "StatusContext",
                                                    "context": "loop:approvals",
                                                    "state": "ERROR",
                                                },
                                            ]
                                        },
                                    },
                                }
                            }
                        ]
                    },
                }
            ],
        },
        "issues": {
            "pageInfo": {"hasNextPage": False},
            "nodes": [
                {
                    "number": 5,
                    "title": "Linked issue",
                    "url": "https://github.com/org/repo/issues/5",
                    "updatedAt": "2026-12-15T01:00:00Z",
                    "body": "",
                    "labels": {"nodes": [{"name": "kind:bug"}]},
                    "assignees": {"nodes": []},
                    "comments": {"nodes": []},
                    "subIssuesSummary": {"total": 0, "completed": 0},
                }
            ],
        },
    }
    norm = disp.normalize_repo_snapshot(raw)
    assert len(norm["pull_requests"]) == 1
    assert disp.pr_failing_checks(norm["pull_requests"][0]) == ["loop:approvals", "qualify"]
    assert disp.pr_linked_issue_numbers(norm["pull_requests"][0], "org/repo") == {5}


def test_live_graphql_session_field_and_truncated_check_rollup() -> None:
    """GraphQL `issueFieldValues` extracts the `Session` field and truncated rollups detect failure."""
    assert "issueFieldValues" in disp.INTAKE_GRAPHQL
    assert "comments(last: 100)" in disp.INTAKE_GRAPHQL
    assert "contexts(first: 100)" in disp.INTAKE_GRAPHQL
    assert "totalCount" in disp.INTAKE_GRAPHQL

    sid_live = "c" * 32
    raw = {
        "pullRequests": {
            "pageInfo": {"hasNextPage": False},
            "nodes": [
                {
                    "number": 90,
                    "title": "Many checks PR",
                    "url": "https://github.com/org/repo/pull/90",
                    "isDraft": False,
                    "updatedAt": "2026-12-15T01:00:00Z",
                    "headRefName": "fix/90",
                    "headRefOid": "000000000090",
                    "body": "Refs #88 and Related to #89; see other/repo#999",
                    "labels": {"nodes": []},
                    "closingIssuesReferences": {"nodes": []},
                    "comments": {"nodes": []},
                    "commits": {
                        "nodes": [
                            {
                                "commit": {
                                    "oid": "000000000090",
                                    "statusCheckRollup": {
                                        "state": "FAILURE",
                                        "contexts": {
                                            "totalCount": 120,
                                            "nodes": [
                                                {
                                                    "__typename": "CheckRun",
                                                    "name": "green-check",
                                                    "status": "COMPLETED",
                                                    "conclusion": "SUCCESS",
                                                }
                                            ],
                                        },
                                    },
                                }
                            }
                        ]
                    },
                }
            ],
        },
        "issues": {
            "pageInfo": {"hasNextPage": False},
            "nodes": [
                {
                    "number": 87,
                    "title": "Field-claimed bug",
                    "url": "https://github.com/org/repo/issues/87",
                    "updatedAt": "2026-12-15T01:00:00Z",
                    "body": "",
                    "issueFieldValues": {
                        "nodes": [
                            {
                                "value": f"https://srv.example/c/{sid_live}",
                                "field": {"name": "Session"},
                            }
                        ]
                    },
                    "labels": {"nodes": [{"name": "kind:bug"}]},
                    "assignees": {"nodes": []},
                    "comments": {"nodes": []},
                    "subIssuesSummary": {"total": 0, "completed": 0},
                }
            ],
        },
    }
    norm = disp.normalize_repo_snapshot(raw)
    assert disp.extract_issue_session(norm["issues"][0]) == sid_live
    # Truncated failing rollup still surfaces failure even when visible contexts succeeded
    assert norm["pull_requests"][0]["checks_truncated"] is True
    assert disp.pr_failing_checks(norm["pull_requests"][0]) == ["rollup:failure"]
    # Bare #N references in PR body link same-repo issues while ignoring cross-repo refs
    assert disp.pr_linked_issue_numbers(norm["pull_requests"][0], "org/repo") == {88, 89}


def test_sessionless_assigned_comment_preserves_prior_session_claim() -> None:
    """An `Assigned: @b` comment without a `Session:` line must not erase an earlier session claim."""
    sid_running = "d" * 32
    issue = _issue(
        95,
        title="Claimed bug",
        labels=["kind:bug"],
        comments=[
            f"Assigned: @lead-a\nSession: https://srv.example/c/{sid_running}",
            "Assigned: @lead-b",
        ],
    )
    assert disp.extract_issue_session(issue) == sid_running
    adapter = disp.StaticRuntimeAdapter({sid_running: "running"})
    report = disp.sweep(
        ["org/repo"],
        fetch=lambda _r: {"issues": [issue], "pull_requests": []},
        adapter=adapter,
        cos_session="cos-1",
    )
    assert report["decisions"][0]["action"] == "skip"
    assert report["decisions"][0]["reason"] == "active_session_claim:running"


def test_cli_dry_run_and_bootstrap_fail_closed_without_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without --server, cos.yml server, env, or --session-status-json, --dry-run and --bootstrap exit 2."""
    monkeypatch.delenv("RUNNER_SERVER_URL", raising=False)
    monkeypatch.delenv("OMNIGENT_SERVER", raising=False)
    snap_path = tmp_path / "snap.json"
    snap_path.write_text(json.dumps({"org/repo": {"issues": [], "pull_requests": []}}))

    for flag in ("--dry-run", "--bootstrap"):
        rc = disp.main(
            [
                "--home",
                str(tmp_path),
                "--repo",
                "org/repo",
                "--snapshot-json",
                str(snap_path),
                flag,
            ]
        )
        assert rc == 2
        assert "no runtime server configured" in capsys.readouterr().err


def test_an_item_with_an_open_ask_is_skipped_and_an_unreadable_store_dispatches_nothing() -> None:
    snapshot = {
        "pull_requests": [_pr(3, labels=["loop:dequeued"])],
        "issues": [_issue(1, labels=["kind:bug"]), _issue(2, labels=["approved:spec"])],
    }
    adapter = disp.StaticRuntimeAdapter()

    def swept(open_asks: Any) -> tuple[dict[str, str], list[Any]]:
        report = disp.sweep(
            ["Org/repo"],
            fetch=lambda _repo: snapshot,
            adapter=adapter,
            cos_session="c" * 32,
            open_asks=open_asks,
        )
        return {d["item"]: d["reason"] for d in report["decisions"]}, report["errors"]

    def down() -> frozenset[str]:
        raise RuntimeError("no server")

    assert swept(down) == ({}, [{"repo": "Org/repo", "error": "open asks not read: no server"}])
    assert adapter.sent == []
    reasons, _ = swept(lambda: frozenset({"org/repo#1", "org/repo#3", "org/other#2"}))
    assert reasons["issue#1"] == reasons["pr#3"] == "open_ask"
    assert [sent["message"].split("#")[1][:1] for sent in adapter.sent] == ["2"]
