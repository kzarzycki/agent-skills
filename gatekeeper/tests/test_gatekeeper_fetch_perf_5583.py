"""Gatekeeper git fetch O(1) batching, local commit skip, and scoped record_listing cache (#5583)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals
from approvals_repos import git_in


def _init_origin_and_clones(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Create a bare origin repo and two independent clones (`pusher` and `reader`) with separate object stores."""
    origin = tmp_path / "origin.git"
    origin.mkdir()
    git_in(origin, "init", "--bare", "-q", "-b", "main")

    pusher = tmp_path / "pusher"
    git_in(tmp_path, "clone", "-q", str(origin), str(pusher))
    git_in(pusher, "config", "user.email", "loop@example.com")
    git_in(pusher, "config", "user.name", "loop")
    (pusher / "app.py").write_text("v = 0\n")
    git_in(pusher, "add", "-A")
    git_in(pusher, "commit", "-qm", "init")
    git_in(pusher, "push", "-q", "origin", "HEAD:refs/heads/main")

    reader = tmp_path / "reader"
    git_in(tmp_path, "clone", "-q", str(origin), str(reader))
    git_in(reader, "config", "user.email", "loop@example.com")
    git_in(reader, "config", "user.name", "loop")
    return origin, pusher, reader


def _push_fake_record(
    pusher: Path,
    *,
    head: str,
    tree: str,
    command: str,
    env: dict[str, str],
    inputs: str | None = None,
    ref_suffix: str = "",
    when: int = 1_700_000_000,
) -> tuple[str, str]:
    """Create and push a valid gate record commit from `pusher` to `origin`, returning `(ref, commit)`."""
    desc = approvals.described(tree, head, command)
    lines = [desc, "", f"Env: {json.dumps(env, sort_keys=True)}"]
    if inputs is not None:
        lines.append(f"{approvals.INPUTS}{inputs}")
    msg = "\n".join(lines) + "\n"
    commit_env = (
        os.environ
        | approvals.RECORDER
        | {
            "GIT_AUTHOR_DATE": f"{when} +0000",
            "GIT_COMMITTER_DATE": f"{when} +0000",
        }
    )
    commit = subprocess.run(
        ["git", "-C", str(pusher), "commit-tree", tree, "-p", head, "-m", msg],
        check=True,
        capture_output=True,
        text=True,
        env=commit_env,
    ).stdout.strip()
    name = approvals.record_name(tree, command) + ref_suffix
    ref = approvals.RECORD_REF.format(name)
    git_in(pusher, "push", "-q", "--no-verify", "origin", f"{commit}:{ref}")
    return ref, commit


def _spy_git(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Record every `approvals.git(...)` invocation while delegating to the real implementation."""
    calls: list[tuple[str, ...]] = []
    real_git = approvals.git

    def wrapped(*args: str) -> str:
        calls.append(args)
        return real_git(*args)

    monkeypatch.setattr(approvals, "git", wrapped)
    return calls


@pytest.mark.parametrize("count", [2, 10])
def test_git_fetch_count_is_o1_across_n_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    """`input_candidates()` + `read_record()` keep `git fetch` O(1) regardless of N records of one command."""
    _, pusher, reader = _init_origin_and_clones(tmp_path)
    command = "pytest -q"
    env: dict[str, str] = {}
    inputs_key = "a" * 40
    expected_trees: list[str] = []

    for idx in range(count):
        (pusher / "app.py").write_text(f"v = {idx + 1}\n")
        git_in(pusher, "add", "-A")
        git_in(pusher, "commit", "-qm", f"change {idx + 1}")
        head = git_in(pusher, "rev-parse", "HEAD").strip()
        tree = git_in(pusher, "rev-parse", "HEAD^{tree}").strip()
        expected_trees.append(tree)
        _push_fake_record(
            pusher,
            head=head,
            tree=tree,
            command=command,
            env=env,
            inputs=inputs_key,
            when=1_700_000_000 + idx,
        )

    monkeypatch.chdir(reader)
    calls = _spy_git(monkeypatch)

    # 1. input_candidates() fetches all N missing record commits in a single batch `git fetch`.
    trees = approvals.input_candidates(command, inputs_key)
    assert set(trees) == set(expected_trees)
    fetches_after_candidates = [c for c in calls if c and c[0] == "fetch"]
    assert len(fetches_after_candidates) == 1

    # 2. Reading every record via read_record() skips `git fetch` because all commits are now local.
    listed = approvals.record_listing(f"*-{approvals.gate_key(command)}")
    assert len(listed) == count
    for commit, ref in listed:
        tree = ref.rsplit("/", 1)[1].split("-", 1)[0]
        rec, err = approvals.read_record(ref, commit, tree, command, env)
        assert rec is not None, err
        assert rec["inputs"] == inputs_key

    fetches_after_reads = [c for c in calls if c and c[0] == "fetch"]
    assert len(fetches_after_reads) == 1

    # 3. A second input_candidates() run needs zero fetches since all commits are already local.
    assert set(approvals.input_candidates(command, inputs_key)) == set(expected_trees)
    assert len([c for c in calls if c and c[0] == "fetch"]) == 1


def test_read_record_skips_fetch_when_commit_is_local(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`read_record()` fetches once when missing, then skips `git fetch` when `cat-file -e` finds the commit."""
    _, pusher, reader = _init_origin_and_clones(tmp_path)
    command = "pytest -q"
    env: dict[str, str] = {}
    head = git_in(pusher, "rev-parse", "HEAD").strip()
    tree = git_in(pusher, "rev-parse", "HEAD^{tree}").strip()
    ref, commit = _push_fake_record(pusher, head=head, tree=tree, command=command, env=env)

    monkeypatch.chdir(reader)
    calls = _spy_git(monkeypatch)

    # First read: commit not yet local -> 1 fetch.
    rec1, err1 = approvals.read_record(ref, commit, tree, command, env)
    assert rec1 is not None, err1
    assert len([c for c in calls if c and c[0] == "fetch"]) == 1
    assert any(c[:2] == ("cat-file", "-e") for c in calls)

    # Second read: commit is already local -> 0 additional fetches.
    calls.clear()
    rec2, err2 = approvals.read_record(ref, commit, tree, command, env)
    assert rec2 == rec1
    assert err2 == ""
    assert [c for c in calls if c and c[0] == "fetch"] == []
    assert any(c[:2] == ("cat-file", "-e") for c in calls)


def test_reruns_batch_fetches_missing_commits_and_skips_when_local(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`reruns()` batch-fetches all missing rerun commits in one `git fetch`, and skips fetch when already local."""
    _, pusher, reader = _init_origin_and_clones(tmp_path)
    head = git_in(pusher, "rev-parse", "HEAD").strip()
    tree = git_in(pusher, "rev-parse", "HEAD^{tree}").strip()
    rerun_env = {approvals.RERUN_VAR: "1"}

    expected: set[tuple[str, str]] = set()
    for idx in range(6):
        ref, commit = _push_fake_record(
            pusher,
            head=head,
            tree=tree,
            command=f"{approvals.RERUN_VAR}=1 pytest -q",
            env=rerun_env,
            ref_suffix=f"-{idx:08x}",
            when=1_700_000_100 + idx,
        )
        expected.add((ref, commit.lower()))

    monkeypatch.chdir(reader)
    calls = _spy_git(monkeypatch)

    # First call: 6 missing commits fetched in a single `git fetch`.
    found = approvals.reruns(tree)
    assert set(found) == expected
    assert len([c for c in calls if c and c[0] == "fetch"]) == 1

    # Second call: all 6 commits are local -> 0 `git fetch` calls.
    calls.clear()
    found_again = approvals.reruns(tree)
    assert set(found_again) == expected
    assert [c for c in calls if c and c[0] == "fetch"] == []


def test_record_listing_reused_in_scope_and_invalidated_on_write_and_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`record_listing()` is cached inside `record_listing_scope()`, invalidated by writes/deletes, and uncached outside."""
    _, pusher, reader = _init_origin_and_clones(tmp_path)
    head = git_in(pusher, "rev-parse", "HEAD").strip()
    tree = git_in(pusher, "rev-parse", "HEAD^{tree}").strip()
    ref1, _ = _push_fake_record(pusher, head=head, tree=tree, command="cmd-one", env={})

    monkeypatch.chdir(reader)
    calls = _spy_git(monkeypatch)

    # Outside a scope: never caches (test isolation).
    assert len(approvals.record_listing(f"{tree}-*")) == 1
    assert len(approvals.record_listing(f"{tree}-*")) == 1
    assert len([c for c in calls if c and c[0] == "ls-remote"]) == 2

    # Inside a scope: reused across calls; mutating returned list does not corrupt cache.
    calls.clear()
    with approvals.record_listing_scope():
        first = approvals.record_listing(f"{tree}-*")
        assert [ref for _, ref in first] == [ref1]
        first.clear()
        second = approvals.record_listing(f"{tree}-*")
        assert [ref for _, ref in second] == [ref1]
        assert len([c for c in calls if c and c[0] == "ls-remote"]) == 1

        # Writing a new record via push_record() invalidates the cache.
        monkeypatch.setattr(approvals, "stale_copy", lambda: None)
        ref2 = approvals.push_record(
            {
                "head": head,
                "tree": tree,
                "command": "cmd-two",
                "exit": 0,
                "env": {},
                "time": "2026-01-01T00:00:00Z",
            }
        )
        after_push = approvals.record_listing(f"{tree}-*")
        assert {ref for _, ref in after_push} == {ref1, ref2}
        assert len([c for c in calls if c and c[0] == "ls-remote"]) == 2

        # Deleting records via drop_records() invalidates the cache.
        monkeypatch.setattr(approvals, "open_heads", list)
        monkeypatch.setattr(approvals, "live_input_keys", lambda *_a, **_kw: set())
        approvals.RECORDS_DROPPED[0] = False
        approvals.drop_records([head])
        after_drop = approvals.record_listing(f"{tree}-*")
        assert after_drop == []
        assert len([c for c in calls if c and c[0] == "ls-remote"]) == 3

    # Scope exited: cache is gone, no leaked state.
    assert approvals._RECORD_LISTING_CACHE.get() is None


def test_check_reuses_record_listing_within_single_invocation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`check()` enters `record_listing_scope()` for its invocation and clears it on exit."""
    _, pusher, reader = _init_origin_and_clones(tmp_path)
    head = git_in(pusher, "rev-parse", "HEAD").strip()
    tree = git_in(pusher, "rev-parse", "HEAD^{tree}").strip()
    _push_fake_record(pusher, head=head, tree=tree, command="cmd-one", env={})

    monkeypatch.chdir(reader)
    calls = _spy_git(monkeypatch)

    def fake_stalled() -> int:
        assert len(approvals.record_listing(f"{tree}-*")) == 1
        assert len(approvals.record_listing(f"{tree}-*")) == 1
        return 0

    monkeypatch.setattr(approvals, "stalled", fake_stalled)
    assert approvals.check("stalled", None) == 0
    assert len([c for c in calls if c and c[0] == "ls-remote"]) == 1
    assert approvals._RECORD_LISTING_CACHE.get() is None


def test_land_wait_refreshes_record_listing_on_every_poll_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`land --wait` reuses `record_listing()` within one poll round and re-lists fresh on every subsequent poll."""
    _, pusher, reader = _init_origin_and_clones(tmp_path)
    head = git_in(pusher, "rev-parse", "HEAD").strip()
    tree = git_in(pusher, "rev-parse", "HEAD^{tree}").strip()
    ref1, _ = _push_fake_record(pusher, head=head, tree=tree, command="cmd-one", env={})

    monkeypatch.chdir(reader)
    calls = _spy_git(monkeypatch)

    seen_per_round: list[set[str]] = []
    round_num = 0

    def fake_landing_run(_pr: Any, _only: bool = False) -> tuple[int, bool]:
        nonlocal round_num
        round_num += 1
        first = approvals.record_listing(f"{tree}-*")
        second = approvals.record_listing(f"{tree}-*")
        assert first == second
        seen_per_round.append({ref for _, ref in first})
        if round_num == 1:
            return approvals.WAITING, True
        return 0, False

    ref2_holder: list[str] = []

    def fake_sleep(_seconds: float) -> None:
        # Simulate another session pushing a new record between poll round 1 and round 2.
        ref2, _ = _push_fake_record(pusher, head=head, tree=tree, command="cmd-two", env={})
        ref2_holder.append(ref2)

    monkeypatch.setattr(approvals, "landing_run", fake_landing_run)
    monkeypatch.setattr(approvals, "land_wait", lambda: 60)
    monkeypatch.setattr(approvals, "poll_seconds", lambda _quiet: 0)
    monkeypatch.setattr(approvals, "sweep_records", lambda: None)
    monkeypatch.setattr(approvals, "sweep_upgrade", lambda: None)
    monkeypatch.setattr(approvals.time, "sleep", fake_sleep)

    code = approvals.wait_loop(None, False)
    assert code == 0
    assert round_num == 2
    assert seen_per_round == [{ref1}, {ref1, ref2_holder[0]}]
    # 4 record_listing() calls across 2 poll rounds -> exactly 2 ls-remote calls (1 per round).
    assert len([c for c in calls if c and c[0] == "ls-remote"]) == 2
    assert approvals._RECORD_LISTING_CACHE.get() is None
