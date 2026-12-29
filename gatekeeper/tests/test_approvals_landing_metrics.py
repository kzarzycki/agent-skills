"""#5659: what `land` keeps of a PR's timing before it deletes the PR's records, and the runs it reads it from."""

from __future__ import annotations

import json
import socket
import time
from typing import Any

import pytest
from approvals_harness import (
    approvals,
    git_in,
    lands,  # noqa: F401
)
from test_approvals_github_queue import queue  # noqa: F401

timing = approvals.landing_timing


def entry_of(lands: dict[str, Any], number: int) -> dict[str, Any]:
    bodies = [body for n, body in lands["timing"] if n == number]
    assert len(bodies) == 1, lands["timing"]
    return json.loads(bodies[0].split("```json\n")[1].split("\n```")[0])


def run_refs(lands: dict[str, Any]) -> list[str]:
    listed = git_in(lands["origin"], "for-each-ref", "--format=%(refname)", "refs/loop/run")
    return listed.split()


def test_landing_metrics_entry_survives_the_records_and_holds_a_failed_run_and_its_rerun(
    lands: dict[str, Any],
) -> None:
    (lands["origin"] / "hooks" / "pre-receive").unlink()  # a host may delete refs/loop/
    head = lands["open"](7, {"7.txt": "7\n", "flaky.txt": ""})
    git_in(lands["work"], "switch", "-q", "--detach", head)
    (lands["work"] / ".git" / "info" / "exclude").write_text(
        "*\n"
    )  # the fixture's untracked policy
    assert approvals.main(["local-ci", "--record"]) != 0  # flaky.txt: the first two runs fail
    assert approvals.main(["local-ci", "--record"]) != 0
    assert approvals.main(["local-ci", "--record"]) == 0
    assert len(run_refs(lands)) == 3
    lands["pulls"][7]["baseRefOid"] = git_in(lands["origin"], "rev-parse", "main").strip()
    code, lines = lands["land"]("7")
    assert code == 0, lines
    assert git_in(lands["origin"], "for-each-ref", "refs/loop/gate", "refs/heads/loop-gate") == ""
    assert run_refs(lands) == [], chr(10).join(lines + [str(c) for c in lands["comments"]])
    found = entry_of(lands, 7)
    ids = {run["host"] for run in found["runs"]}
    assert ids == {timing.host_id(socket.gethostname())}
    assert socket.gethostname() not in ids and all(len(each) == 8 for each in ids)
    assert sorted(run["result"] for run in found["runs"]) == ["failed", "failed", "passed"]
    assert all(run["slot_wait"] == 0 and run["runner"] for run in found["runs"])
    assert found["opened"] <= found["proof"] <= found["merged"]
    assert [(v["head"], v["satisfied"]) for v in found["verdicts"]] == [(head, True)]
    assert len(found["commits"]) == 1
    assert {run["head"] for run in found["runs"]} == {head}
    assert approvals.keep_timing(lands["pulls"][7]) == []
    entry_of(lands, 7)  # a second land of it posts no second entry


def test_landing_metrics_wait_is_what_the_prefix_reports_else_unknown(tmp_path) -> None:
    waited = tmp_path / "waited"
    assert timing.read_wait(waited, prefixed=False) == 0
    assert timing.read_wait(waited, prefixed=True) is None
    waited.write_text("42\n")
    assert timing.read_wait(waited, prefixed=True) == 42


def test_landing_metrics_runs_of_a_pull_are_its_heads_trees_and_branch() -> None:
    runs = [
        ("a", 0, {"head": "h1", "tree": "x", "branch": "other", "at": "2026-01-01T00:00:00Z"}),
        ("b", 0, {"head": "z", "tree": "t1", "branch": "other", "at": "2026-01-01T00:00:00Z"}),
        ("c", 0, {"head": "z", "tree": "x", "branch": "pr7", "at": "2026-01-02T00:00:00Z"}),
        ("d", 0, {"head": "z", "tree": "x", "branch": "pr7", "at": "2025-01-01T00:00:00Z"}),
        ("e", 0, {"head": "z", "tree": "x", "branch": None, "pulls": [6, 7]}),
    ]
    found = timing.of_pull(runs, ["h1"], ["t1"], "pr7", "2026-01-01T00:00:00Z", 7)
    assert [ref for ref, _, _ in found] == ["a", "b", "c", "e"]


def test_landing_metrics_a_queue_merged_pr_gets_its_entry(queue: dict[str, Any]) -> None:
    queue["opened"](6)
    queue["queue_merge"](6)
    code, lines = queue["land"]()
    assert code == 0, lines
    assert entry_of(queue, 6)["merged"]


def test_landing_metrics_the_last_proof_is_one_from_before_the_merge() -> None:
    opened, merged = "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
    assert timing.entry(opened, merged, [], [], [])["proof"] is None
    later = "2026-01-03T00:00:00Z"
    assert timing.entry(opened, merged, [], [], [], [later])["proof"] is None
    assert timing.entry(opened, merged, [], [], [], [opened, later])["proof"] == opened


def test_landing_metrics_a_combined_run_counts_for_each_member_and_outlives_the_first(
    lands: dict[str, Any],
) -> None:
    (lands["origin"] / "hooks" / "pre-receive").unlink()
    lands["open"](7, {"7.txt": "7\n"})
    lands["open"](8, {"8.txt": "8\n"})
    work = lands["work"]
    git_in(work, "switch", "-q", "--detach", "origin/main")
    (work / ".git" / "info" / "exclude").write_text("*\n")
    combined = git_in(work, "rev-parse", "HEAD").strip()
    batched = approvals.BATCH_PULLS.set((7, 8))
    try:
        step = {"name": "test"}
        approvals.run_logged(combined, "f" * 40, step, 0, 5, 0, "")
    finally:
        approvals.BATCH_PULLS.reset(batched)
    for number in (7, 8):
        approvals.drop_runs(approvals.keep_timing(lands["pulls"][number]))
        [run] = entry_of(lands, number)["runs"]
        assert run["step"] == "test" and run["combined"] is True


def test_landing_metrics_commits_of_a_base_not_yet_fetched_are_read(
    queue: dict[str, Any], tmp_path
) -> None:
    queue["opened"](6)
    other = tmp_path / "other"
    git_in(tmp_path, "clone", "-q", str(queue["origin"]), str(other))
    who = ("-c", "user.name=x", "-c", "user.email=x@x")
    git_in(other, *who, "commit", "-q", "--allow-empty", "-m", "moved")
    git_in(other, "push", "-q", "origin", "HEAD:refs/heads/main")
    queue["queue_merge"](6)
    queue["pulls"][6]["baseRefOid"] = git_in(other, "rev-parse", "HEAD").strip()
    code, lines = queue["land"]("6")
    assert code == 0, lines
    assert entry_of(queue, 6)["commits"]


def test_landing_metrics_unreadable_commits_are_null(lands: dict[str, Any]) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    lands["pulls"][7]["baseRefOid"] = "f" * 40
    approvals.keep_timing(lands["pulls"][7])
    assert entry_of(lands, 7)["commits"] is None


def test_landing_metrics_a_machine_fault_is_not_a_failed_run(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    head = lands["open"](7, {"7.txt": "7\n"})
    monkeypatch.setattr(approvals, "settings", lambda _loop: {"machine_exit": 78})
    monkeypatch.setattr(approvals, "project", lambda: (None, None))
    pushed: list[str] = []
    monkeypatch.setattr(timing, "push_run", lambda _g, _r, run, *_a: pushed.append(run["result"]))
    for code in (78, 1, 0):
        approvals.run_logged(head, "t", {"name": "test"}, code, 1, 0, "")
    assert pushed == ["machine", "failed", "passed"]


def test_landing_metrics_a_run_goes_to_a_branch_where_the_ref_is_refused(
    lands: dict[str, Any],
) -> None:
    hook = lands["origin"] / "hooks" / "pre-receive"
    hook.write_text(
        '#!/bin/sh\nwhile read o n r; do case "$r" in refs/loop/*) exit 1;; esac; done\n'
    )
    head = lands["open"](7, {"7.txt": "7\n"})
    approvals.run_logged(head, "a" * 40, {"name": "test"}, 0, 1, 0, "")
    listed = git_in(lands["origin"], "for-each-ref", "--format=%(refname)", "refs/heads/loop-run")
    assert len(listed.split()) == 1
    assert [run["step"] for _, _, run in timing.read_runs(approvals.git, "origin")] == ["test"]


def test_landing_metrics_only_old_runs_are_swept_and_an_entry_keeps_the_newest() -> None:
    old, new = time.time() - timing.RUN_AGE - 60, time.time()
    assert timing.aged([("old", int(old), {}), ("new", int(new), {})]) == ["old"]
    runs = [{"at": f"{n:04d}", "result": "failed"} for n in range(timing.MAX_RUNS + 1)]
    kept = timing.entry("a", "b", [], [], runs)["runs"]
    assert len(kept) == timing.MAX_RUNS and kept[0]["at"] == "0001"


def test_landing_metrics_land_sweeps_an_old_run_of_no_pr(lands: dict[str, Any]) -> None:
    (lands["origin"] / "hooks" / "pre-receive").unlink()
    when = {"GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z", "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z"}
    timing.push_run(approvals.git, "origin", {"step": "old"}, "b" * 40, approvals.RECORDER | when)
    assert len(run_refs(lands)) == 1
    approvals.drop_runs([])
    assert run_refs(lands) == []
