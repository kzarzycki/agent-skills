"""#5556: line-buffer stdout/stderr, flush before sweeps, skip post-land sweeps on refusal, and bound sweep CPU."""

from __future__ import annotations

import io
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals, gatekeeper_md, git_in


class _ReconfigurableStream(io.StringIO):
    """In-memory stream that records reconfigure() and flush() calls."""

    def __init__(self, *, fail_reconfigure: Exception | None = None) -> None:
        super().__init__()
        self.reconfigured: list[dict[str, Any]] = []
        self.flushed = 0
        self._fail_reconfigure = fail_reconfigure

    def reconfigure(self, **kwargs: Any) -> None:
        if self._fail_reconfigure is not None:
            raise self._fail_reconfigure
        self.reconfigured.append(kwargs)

    def flush(self) -> None:
        self.flushed += 1
        super().flush()


def test_main_configures_line_buffering_on_stdout_and_stderr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = _ReconfigurableStream()
    err = _ReconfigurableStream()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    assert approvals.main(["match-hosts"]) == 1
    assert out.reconfigured == [{"line_buffering": True}]
    assert err.reconfigured == [{"line_buffering": True}]


@pytest.mark.parametrize(
    "make_stream",
    [
        io.StringIO,
        lambda: _ReconfigurableStream(fail_reconfigure=OSError("not supported")),
        lambda: _ReconfigurableStream(fail_reconfigure=ValueError("closed")),
    ],
    ids=["stringio-no-reconfigure", "reconfigure-oserror", "reconfigure-valueerror"],
)
def test_main_handles_non_reconfigurable_streams_gracefully(
    monkeypatch: pytest.MonkeyPatch, make_stream: Any
) -> None:
    monkeypatch.setattr(sys, "stdout", make_stream())
    monkeypatch.setattr(sys, "stderr", make_stream())
    assert approvals.main(["match-hosts"]) == 1


def test_landing_flushes_stdout_before_running_sweeps(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []

    class _SpyStdout(io.StringIO):
        def flush(self) -> None:
            events.append("flush")
            super().flush()

    monkeypatch.setattr(sys, "stdout", _SpyStdout())
    monkeypatch.setattr(approvals, "landing_run", lambda *_a, **_k: (0, False))
    monkeypatch.setattr(approvals, "sweep_records", lambda: events.append("sweep_records"))
    monkeypatch.setattr(approvals, "sweep_upgrade", lambda: events.append("sweep_upgrade"))

    assert approvals.landing(123) == (0, False)
    assert events == ["flush", "sweep_records", "sweep_upgrade"]


@pytest.mark.parametrize(
    ("outcome", "raises"),
    [
        ((1, False), False),
        ((3, False), False),
        ((3, True), False),
        (None, True),
    ],
    ids=["refused-exit-1", "waiting-no-retry-exit-3", "waiting-retry", "refused-exception"],
)
def test_landing_skips_sweeps_on_refusal_and_wait(
    monkeypatch: pytest.MonkeyPatch,
    outcome: tuple[int, bool] | None,
    raises: bool,
) -> None:
    called: list[str] = []
    monkeypatch.setattr(approvals, "sweep_records", lambda: called.append("sweep_records"))
    monkeypatch.setattr(approvals, "sweep_upgrade", lambda: called.append("sweep_upgrade"))

    if raises:

        def _raise(*_a: Any, **_k: Any) -> tuple[int, bool]:
            raise approvals.Refused("PR #9 is closed: nothing to land")

        monkeypatch.setattr(approvals, "landing_run", _raise)
        with pytest.raises(approvals.Refused):
            approvals.landing(9)
    else:
        assert outcome is not None
        monkeypatch.setattr(approvals, "landing_run", lambda *_a, **_k: outcome)
        assert approvals.landing(9) == outcome

    assert called == []


def test_drop_records_reads_commit_bodies_in_one_for_each_ref_and_batches_deletes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#5556: large record sets do zero `git show` subprocesses, hoist `forge()`, and batch `git push` deletes."""
    from test_approvals import DROP_RECORDS

    monkeypatch.setattr(approvals, "drop_records", DROP_RECORDS)
    monkeypatch.setattr(approvals, "open_heads", list)
    monkeypatch.setattr(approvals, "live_input_keys", lambda _open, **_kw: {"live-key"})

    forge_calls = 0

    def _forge(*_a: Any, **_kw: Any) -> str:
        nonlocal forge_calls
        forge_calls += 1
        return "origin"

    monkeypatch.setattr(approvals, "forge", _forge)

    stale_ts = str(int(time.time()) - approvals.RECORD_AGE - 7200)
    total_refs = 120
    step_hex = "aabbccddeeff"
    # Build 120 stale record refs: 1 kept by live_inputs (newest), 119 deleted in ceil(119/50)=3 push batches.
    chunks: list[str] = []
    for i in range(total_refs):
        tree_hex = f"{i:040x}"
        ref = f"refs/loop/records-ref/{tree_hex}-{step_hex}"
        body = (
            "Gate pass\n\nInputs: live-key\n"
            if i == total_refs - 1
            else "Gate pass\n\nInputs: stale-key\n"
        )
        chunks.append(f"{ref}\0{stale_ts}\0{body}\0\n")
    for_each_ref_out = "".join(chunks)

    git_calls: list[tuple[str, ...]] = []
    deleted_refspecs: list[str] = []

    def _git(*args: str) -> str:
        git_calls.append(args)
        if args[0] == "fetch":
            return ""
        if args[0] == "for-each-ref":
            return for_each_ref_out
        if args[0] == "push":
            deleted_refspecs.extend(a for a in args if a.startswith(":"))
            return ""
        raise AssertionError(f"unexpected git call: {args}")

    monkeypatch.setattr(approvals, "git", _git)

    approvals.drop_records([])

    assert forge_calls == 1
    assert not any(call[0] == "show" for call in git_calls)
    push_calls = [call for call in git_calls if call[0] == "push"]
    assert len(push_calls) == 3  # 119 refs in batches of 50 -> 50 + 50 + 19
    assert len(deleted_refspecs) == total_refs - 1
    assert f":refs/loop/gate/{total_refs - 1:040x}-{step_hex}" not in deleted_refspecs


def test_drop_records_batch_delete_falls_back_per_ref_on_non_permission_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from test_approvals import DROP_RECORDS

    monkeypatch.setattr(approvals, "drop_records", DROP_RECORDS)
    monkeypatch.setattr(approvals, "open_heads", list)
    monkeypatch.setattr(approvals, "live_input_keys", lambda _open, **_kw: set())
    monkeypatch.setattr(approvals, "forge", lambda *_a, **_kw: "origin")

    stale_ts = str(int(time.time()) - approvals.RECORD_AGE - 7200)
    step_hex = "aabbccddeeff"
    ref_ok = f"refs/loop/records-ref/{'1' * 40}-{step_hex}"
    ref_bad = f"refs/loop/records-ref/{'2' * 40}-{step_hex}"
    listed = f"{ref_ok} {stale_ts}\n{ref_bad} {stale_ts}\n"
    deleted: list[str] = []

    def _git(*args: str) -> str:
        if args[0] == "fetch":
            return ""
        if args[0] == "for-each-ref":
            return listed
        if args[0] == "push":
            specs = [a for a in args if a.startswith(":")]
            if any(f"{'2' * 40}-{step_hex}" in s for s in specs):
                raise subprocess.CalledProcessError(1, "git", stderr="remote: hook rejected")
            deleted.extend(specs)
            return ""
        raise AssertionError(f"unexpected git call: {args}")

    monkeypatch.setattr(approvals, "git", _git)

    approvals.drop_records([])

    assert deleted == [f":refs/loop/gate/{'1' * 40}-{step_hex}"]
    out = capsys.readouterr().out
    assert (
        f"the record branch refs/loop/gate/{'2' * 40}-{step_hex} was not deleted: remote: hook rejected"
        in out
    )


def test_live_input_keys_lists_each_unique_tree_once_across_multiple_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#5556: live_input_keys runs `git ls-tree` once per unique tree rather than once per (tree, step)."""
    work = tmp_path / "work"
    work.mkdir()
    git_in(work, "init", "-q", "-b", "main")
    git_in(work, "config", "user.email", "loop@example.com")
    git_in(work, "config", "user.name", "loop")
    (work / "a.py").write_text("a = 1\n")
    (work / "b.py").write_text("b = 1\n")
    (work / "c.py").write_text("c = 1\n")
    git_in(work, "add", "-A")
    git_in(work, "commit", "-qm", "init")
    base_tree = git_in(work, "rev-parse", "HEAD^{tree}").strip()

    text = gatekeeper_md(
        "checks:\n  steps:\n"
        "    - name: s1\n      command: true s1\n      where: any\n      paths: [a.py]\n"
        "    - name: s2\n      command: true s2\n      where: any\n      paths: [b.py]\n"
        "    - name: s3\n      command: true s3\n      where: any\n      paths: [c.py]\n"
    )
    monkeypatch.setattr(approvals, "project", lambda: (None, approvals.Policy(text)))
    monkeypatch.setattr(approvals, "default_branch", lambda: "main")
    monkeypatch.setattr(approvals, "tree_of", lambda _ref: base_tree)
    monkeypatch.chdir(work)

    real_git = approvals.git
    ls_tree_calls = 0

    def _counting_git(*args: str) -> str:
        nonlocal ls_tree_calls
        if args and args[0] == "ls-tree":
            ls_tree_calls += 1
        return real_git(*args)

    monkeypatch.setattr(approvals, "git", _counting_git)

    keys = approvals.live_input_keys({base_tree}, remote="origin")
    assert keys is not None and len(keys) == 3
    assert ls_tree_calls == 1


def test_upgrade_sweep_short_circuits_on_swept_marker_and_batches_deletes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#5556: upgrade_sweep(force=False) checks only SWEPT first; when running, it batches deletes and stops on 403."""
    from test_approvals import UPGRADE_SWEEP

    ls_calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(approvals, "forge", lambda *_a, **_kw: "origin")
    monkeypatch.setattr(
        approvals,
        "git",
        lambda *args: ls_calls.append(args) or f"{'a' * 40}\t{approvals.SWEPT}\n",
    )

    UPGRADE_SWEEP(force=False)
    assert ls_calls == [("ls-remote", "origin", approvals.SWEPT)]

    # When SWEPT is absent and 75 claude/ branches are finished, deletes are batched into 2 git pushes.
    branch_refs = [f"refs/heads/claude/done-{i}" for i in range(75)]
    listing = "".join(f"{'b' * 40}\t{ref}\n" for ref in branch_refs)
    push_calls: list[tuple[str, ...]] = []

    def _git_batch(*args: str) -> str:
        if args[0] == "ls-remote":
            return "" if args == ("ls-remote", "origin", approvals.SWEPT) else listing
        if args[0] == "update-ref":
            return ""
        if args[0] == "push":
            push_calls.append(args)
            return ""
        if args[0] == "hash-object":
            return "c" * 40 + "\n"
        raise AssertionError(f"unexpected git call: {args}")

    monkeypatch.setattr(approvals, "git", _git_batch)
    monkeypatch.setattr(
        approvals.github,
        "rest_pages",
        lambda *_a, **_kw: [
            {"state": "closed", "ref": r.removeprefix("refs/heads/")} for r in branch_refs
        ],
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_kw: subprocess.CompletedProcess([], 0, stdout="d" * 40 + "\n", stderr=""),
    )

    UPGRADE_SWEEP(force=False)

    delete_pushes = [c for c in push_calls if any(a.startswith(":refs/heads/claude/") for a in c)]
    assert len(delete_pushes) == 2  # 75 branches -> 50 + 25
    assert (
        sum(len([a for a in c if a.startswith(":refs/heads/claude/")]) for c in delete_pushes) == 75
    )


def test_upgrade_sweep_stops_early_on_delete_refused_403(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from test_approvals import UPGRADE_SWEEP

    branch_refs = [f"refs/heads/claude/done-{i}" for i in range(120)]
    listing = "".join(f"{'b' * 40}\t{ref}\n" for ref in branch_refs)
    push_attempts = 0

    def _git_403(*args: str) -> str:
        nonlocal push_attempts
        if args[0] == "ls-remote":
            return "" if args == ("ls-remote", "origin", approvals.SWEPT) else listing
        if args[0] == "update-ref":
            return ""
        if args[0] == "push":
            push_attempts += 1
            raise subprocess.CalledProcessError(1, "git", stderr="HTTP 403 not permitted")
        raise AssertionError(f"unexpected git call: {args}")

    monkeypatch.setattr(approvals, "forge", lambda *_a, **_kw: "origin")
    monkeypatch.setattr(approvals, "git", _git_403)
    monkeypatch.setattr(
        approvals.github,
        "rest_pages",
        lambda *_a, **_kw: [
            {"state": "closed", "ref": r.removeprefix("refs/heads/")} for r in branch_refs
        ],
    )

    UPGRADE_SWEEP(force=False)
    assert push_attempts == 1
    assert "was not deleted: HTTP 403 not permitted" in capsys.readouterr().out
