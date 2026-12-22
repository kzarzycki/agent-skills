"""Hypothesis property-based invariants for the stateless intake dispatcher (#4327)."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch

from hypothesis import given
from hypothesis import strategies as st

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
_spec = importlib.util.spec_from_file_location(
    "intake_dispatcher", SCRIPTS / "intake_dispatcher.py"
)
assert _spec and _spec.loader
disp = importlib.util.module_from_spec(_spec)
sys.modules["intake_dispatcher"] = disp
_spec.loader.exec_module(disp)


@contextmanager
def in_memory_state() -> Iterator[Path]:
    """A state file held in memory, through the same JSON encoding as `DedupeStore` on disk: a save per sweep
    on a real file made these properties' predecessor outrun `timeouts.test_budget` on a loaded runner (#4979). The real file is
    written by the dry-run property below."""
    path = Path("in-memory-state.json")
    stored: dict[str, str] = {}

    def load(state: Path | None) -> Any:
        assert state == path
        raw = stored.get("text")
        return disp.DedupeStore(json.loads(raw)["entries"] if raw else None)

    def save(store: Any, state: Path) -> None:
        assert state == path
        stored["text"] = json.dumps({"version": 1, "entries": store.entries})

    with patch.object(disp.DedupeStore, "load", load), patch.object(disp.DedupeStore, "save", save):
        yield path


LABEL_POOL = st.lists(
    st.sampled_from(
        [
            "kind:bug",
            "approved:spec",
            "epic",
            "EPIC",
            "needs-owner",
            "loop:hold",
            "kind:enhancement",
            "size:S",
        ]
    ),
    max_size=5,
)

SESSION_STATES = st.sampled_from(["running", "idle", "stopped", "archived", "missing", "unknown"])
HEX_SID = st.text(alphabet="0123456789abcdef", min_size=32, max_size=32)


@given(
    number=st.integers(min_value=1, max_value=5000),
    labels=LABEL_POOL,
    sub_total=st.integers(min_value=0, max_value=10),
    has_epic_label=st.booleans(),
)
def test_property_epic_containers_are_never_dispatched(
    number: int,
    labels: list[str],
    sub_total: int,
    has_epic_label: bool,
) -> None:
    """Invariant 1: Any issue labelled `epic` or with sub_issues.total > 0 is never dispatched."""
    full_labels = list(labels)
    if has_epic_label:
        full_labels.append("epic")
    elif sub_total == 0:
        sub_total = 1  # guarantee epic container

    snapshot = {
        "issues": [
            {
                "number": number,
                "title": f"Container #{number}",
                "url": f"https://github.com/org/repo/issues/{number}",
                "updated_at": "2026-12-15T00:00:00Z",
                "body": "",
                "labels": full_labels,
                "assignees": [],
                "comments": [],
                "sub_issues": {"total": sub_total, "completed": 0},
            }
        ],
        "pull_requests": [],
    }
    adapter = disp.StaticRuntimeAdapter()
    report = disp.sweep(
        ["org/repo"],
        fetch=lambda _r: snapshot,
        adapter=adapter,
        cos_session="cos-1",
        now=1000.0,
    )
    assert adapter.sent == []
    assert all(d["action"] != "dispatch" for d in report["decisions"])


@given(
    number=st.integers(min_value=1, max_value=5000),
    issue_kind_label=st.sampled_from(["kind:bug", "approved:spec"]),
    block_via_pr=st.booleans(),
    active_state=st.sampled_from(["running", "idle", "unknown"]),
    sid=HEX_SID,
)
def test_property_active_claims_and_open_prs_suppress_intake(
    number: int,
    issue_kind_label: str,
    block_via_pr: bool,
    active_state: str,
    sid: str,
) -> None:
    """Invariant 2: Open-PR-linked or actively claimed issues are never dispatched."""
    comments = (
        [] if block_via_pr else [{"body": f"Assigned: @dev\nSession: https://srv.example/c/{sid}"}]
    )
    prs = (
        [
            {
                "number": number + 10000,
                "title": f"Work on #{number}",
                "url": "",
                "is_draft": True,
                "updated_at": "2026-12-15T00:00:00Z",
                "head_ref": "feat/work",
                "head_sha": "abc123",
                "body": f"Closes #{number}",
                "labels": [],
                "closing_issues": [number],
                "comments": [],
                "rollup_state": "SUCCESS",
                "checks": [],
            }
        ]
        if block_via_pr
        else []
    )
    snapshot = {
        "issues": [
            {
                "number": number,
                "title": f"Issue #{number}",
                "url": "",
                "updated_at": "2026-12-15T00:00:00Z",
                "body": "",
                "labels": [issue_kind_label],
                "assignees": [],
                "comments": comments,
                "sub_issues": {"total": 0, "completed": 0},
            }
        ],
        "pull_requests": prs,
    }
    adapter = disp.StaticRuntimeAdapter({sid: active_state})
    report = disp.sweep(
        ["org/repo"],
        fetch=lambda _r: snapshot,
        adapter=adapter,
        cos_session="cos-1",
        now=1000.0,
    )
    issue_decisions = [d for d in report["decisions"] if d["item"] == f"issue#{number}"]
    assert len(issue_decisions) == 1
    assert issue_decisions[0]["action"] == "skip"
    assert adapter.sent == []


def _bug_and_dequeued_pr(
    issue_num: int, pr_num: int, sha: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """An unclaimed bug and a dequeued, red PR owned by session "a" * 32: one sweep dispatches both."""
    sid = "a" * 32
    base_issue: dict[str, Any] = {
        "number": issue_num,
        "title": "Bug",
        "url": "",
        "updated_at": "2026-12-15T00:00:00Z",
        "body": "",
        "labels": ["kind:bug"],
        "assignees": [],
        "comments": [],
        "sub_issues": {"total": 0, "completed": 0},
    }
    base_pr: dict[str, Any] = {
        "number": pr_num,
        "title": "Dequeued PR",
        "url": "",
        "is_draft": False,
        "updated_at": "2026-12-15T00:00:00Z",
        "head_ref": "feat/x",
        "head_sha": sha,
        "body": f"Impl: agy/m · Session: https://srv.example/c/{sid}",
        "labels": ["loop:dequeued"],
        "closing_issues": [],
        "comments": [],
        "rollup_state": "FAILURE",
        "checks": [{"name": "qualify", "status": "COMPLETED", "conclusion": "FAILURE"}],
    }
    return base_issue, base_pr


@given(
    issue_num=st.integers(min_value=1, max_value=1000),
    pr_num=st.integers(min_value=1001, max_value=2000),
    sha1=st.text(alphabet="0123456789abcdef", min_size=8, max_size=12),
    sha2=st.text(alphabet="0123456789abcdef", min_size=8, max_size=12),
    extra_check=st.sampled_from(["lint", "unit-tests", "security", "build"]),
    delta=st.floats(min_value=0.0, max_value=599.0, allow_nan=False, allow_infinity=False),
)
def test_property_idempotent_dedupe_and_state_change_re_enables(
    issue_num: int,
    pr_num: int,
    sha1: str,
    sha2: str,
    extra_check: str,
    delta: float,
) -> None:
    """Invariant 3a: Identical sweeps within cooldown emit zero duplicates; a changed head SHA or
    failing check set changes state_hash and re-enables dispatch."""
    sid = "a" * 32
    base_issue, base_pr = _bug_and_dequeued_pr(issue_num, pr_num, sha1)
    base_snapshot: dict[str, Any] = {"issues": [base_issue], "pull_requests": [base_pr]}

    with in_memory_state() as state_file:
        adapter = disp.StaticRuntimeAdapter({sid: "idle"})

        r1 = disp.sweep(
            ["org/repo"],
            fetch=lambda _r: base_snapshot,
            adapter=adapter,
            cos_session="cos-1",
            state_file=state_file,
            now=1000.0,
            cooldown_seconds=600.0,
        )
        assert r1["summary"].get("dispatch", 0) == 2
        sent_after_first = len(adapter.sent)

        # Identical sweep within cooldown -> zero new dispatches
        r2 = disp.sweep(
            ["org/repo"],
            fetch=lambda _r: base_snapshot,
            adapter=adapter,
            cos_session="cos-1",
            state_file=state_file,
            now=1000.0 + delta,
            cooldown_seconds=600.0,
        )
        assert len(adapter.sent) == sent_after_first
        assert all(d["action"] == "deduped" for d in r2["decisions"])

        # Dimension 1: Mutate PR head_sha -> PR re-dispatches immediately, issue stays deduped
        current_pr = dict(base_pr)
        current_issue = dict(base_issue)
        if sha2 != sha1:
            current_pr["head_sha"] = sha2
            r_sha = disp.sweep(
                ["org/repo"],
                fetch=lambda _r: {"issues": [current_issue], "pull_requests": [current_pr]},
                adapter=adapter,
                cos_session="cos-1",
                state_file=state_file,
                now=1000.0 + delta,
                cooldown_seconds=600.0,
            )
            by_item = {d["item"]: d for d in r_sha["decisions"]}
            assert by_item[f"pr#{pr_num}"]["action"] == "dispatch"
            assert by_item[f"issue#{issue_num}"]["action"] == "deduped"

        # Dimension 2: Mutate PR failing check set -> PR re-dispatches immediately, issue stays deduped
        current_pr = {
            **current_pr,
            "checks": [
                {"name": "qualify", "status": "COMPLETED", "conclusion": "FAILURE"},
                {"name": extra_check, "status": "COMPLETED", "conclusion": "FAILURE"},
            ],
        }
        r_checks = disp.sweep(
            ["org/repo"],
            fetch=lambda _r: {"issues": [current_issue], "pull_requests": [current_pr]},
            adapter=adapter,
            cos_session="cos-1",
            state_file=state_file,
            now=1000.0 + delta,
            cooldown_seconds=600.0,
        )
        by_item = {d["item"]: d for d in r_checks["decisions"]}
        assert by_item[f"pr#{pr_num}"]["action"] == "dispatch"
        assert by_item[f"issue#{issue_num}"]["action"] == "deduped"


@given(
    issue_num=st.integers(min_value=1, max_value=1000),
    pr_num=st.integers(min_value=1001, max_value=2000),
    sha1=st.text(alphabet="0123456789abcdef", min_size=8, max_size=12),
    extra_issue_label=st.sampled_from(["priority:high", "area:loop", "size:S"]),
    delta=st.floats(min_value=0.0, max_value=599.0, allow_nan=False, allow_infinity=False),
)
def test_property_label_and_target_changes_re_enable_dispatch(
    issue_num: int,
    pr_num: int,
    sha1: str,
    extra_issue_label: str,
    delta: float,
) -> None:
    """Invariant 3b: Changed labels or a changed target session change state_hash and re-enable
    dispatch. Apart from 3a so each stays well under `timeouts.test_budget` (#4979)."""
    sid = "a" * 32
    sid_alt = "b" * 32
    base_issue, base_pr = _bug_and_dequeued_pr(issue_num, pr_num, sha1)
    base_snapshot: dict[str, Any] = {"issues": [base_issue], "pull_requests": [base_pr]}

    with in_memory_state() as state_file:
        adapter = disp.StaticRuntimeAdapter({sid: "idle", sid_alt: "idle"})

        r1 = disp.sweep(
            ["org/repo"],
            fetch=lambda _r: base_snapshot,
            adapter=adapter,
            cos_session="cos-1",
            state_file=state_file,
            now=1000.0,
            cooldown_seconds=600.0,
        )
        assert r1["summary"].get("dispatch", 0) == 2

        # Dimension 3: Mutate labels (on issue and PR) -> both re-dispatch immediately
        current_issue = {**base_issue, "labels": ["kind:bug", extra_issue_label]}
        current_pr = {**base_pr, "labels": []}  # removed loop:dequeued, still failing checks
        r_labels = disp.sweep(
            ["org/repo"],
            fetch=lambda _r: {"issues": [current_issue], "pull_requests": [current_pr]},
            adapter=adapter,
            cos_session="cos-1",
            state_file=state_file,
            now=1000.0 + delta,
            cooldown_seconds=600.0,
        )
        by_item = {d["item"]: d for d in r_labels["decisions"]}
        assert by_item[f"issue#{issue_num}"]["action"] == "dispatch"
        assert by_item[f"pr#{pr_num}"]["action"] == "dispatch"

        # Dimension 4: Mutate target session (re-route issue to PM + re-route PR to new owner) -> both re-dispatch
        current_pr = {
            **current_pr,
            "body": f"Impl: agy/m · Session: https://srv.example/c/{sid_alt}",
        }
        r_target = disp.sweep(
            ["org/repo"],
            fetch=lambda _r: {"issues": [current_issue], "pull_requests": [current_pr]},
            adapter=adapter,
            cli_routes={"org/repo": "pm-rerouted"},
            cos_session="cos-1",
            state_file=state_file,
            now=1000.0 + delta,
            cooldown_seconds=600.0,
        )
        by_item = {d["item"]: d for d in r_target["decisions"]}
        assert by_item[f"issue#{issue_num}"]["action"] == "dispatch"
        assert by_item[f"issue#{issue_num}"]["target_session"] == "pm-rerouted"
        assert by_item[f"pr#{pr_num}"]["action"] == "dispatch"
        assert by_item[f"pr#{pr_num}"]["target_session"] == sid_alt


@given(
    issues=st.lists(
        st.fixed_dictionaries(
            {
                "number": st.integers(min_value=1, max_value=500),
                "labels": LABEL_POOL,
                "sub_total": st.integers(min_value=0, max_value=3),
            }
        ),
        max_size=6,
        unique_by=lambda x: x["number"],
    ),
    owner_state=SESSION_STATES,
)
def test_property_dry_run_is_pure_and_matches_live_targets(
    issues: list[dict[str, Any]],
    owner_state: str,
) -> None:
    """Invariant 4: dry_run makes zero send/spawn calls, writes no state file, and plans identical targets."""
    sid = "b" * 32
    snapshot = {
        "issues": [
            {
                "number": row["number"],
                "title": f"I{row['number']}",
                "url": "",
                "updated_at": "2026-12-15T00:00:00Z",
                "body": "",
                "labels": row["labels"],
                "assignees": [],
                "comments": [],
                "sub_issues": {"total": row["sub_total"], "completed": 0},
            }
            for row in issues
        ],
        "pull_requests": [
            {
                "number": 999,
                "title": "PR",
                "url": "",
                "is_draft": False,
                "updated_at": "2026-12-15T00:00:00Z",
                "head_ref": "feat/p",
                "head_sha": "1234abcd",
                "body": f"Impl: agy/m · Session: https://srv.example/c/{sid}",
                "labels": ["loop:dequeued"],
                "closing_issues": [],
                "comments": [],
                "rollup_state": "",
                "checks": [],
            }
        ],
    }

    with tempfile.TemporaryDirectory() as tmp:
        dry_state = Path(tmp) / "dry.json"
        live_state = Path(tmp) / "live.json"
        dry_adapter = disp.StaticRuntimeAdapter({sid: owner_state})
        live_adapter = disp.StaticRuntimeAdapter({sid: owner_state})

        dry_rep = disp.sweep(
            ["org/repo"],
            fetch=lambda _r: snapshot,
            adapter=dry_adapter,
            cos_session="cos-1",
            state_file=dry_state,
            now=2000.0,
            dry_run=True,
        )
        live_rep = disp.sweep(
            ["org/repo"],
            fetch=lambda _r: snapshot,
            adapter=live_adapter,
            cos_session="cos-1",
            state_file=live_state,
            now=2000.0,
            dry_run=False,
        )

        assert dry_adapter.sent == []
        assert dry_adapter.spawned == []
        assert not dry_state.exists()

        dry_planned = [
            (d["item"], d["kind"], d["target_session"], d["state_hash"])
            for d in dry_rep["decisions"]
            if d["action"] == "dry_run"
        ]
        live_dispatched = [
            (d["item"], d["kind"], d["target_session"], d["state_hash"])
            for d in live_rep["decisions"]
            if d["action"] == "dispatch"
        ]
        assert dry_planned == live_dispatched
