"""approvals.py: a rerun record is also readable by a base gate that still reads `refs/heads/loop-gate/` (#4540)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals, git_in

REAL_PUSH = approvals.push_record


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    origin, clone = tmp_path / "origin.git", tmp_path / "repo"
    git_in(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    git_in(tmp_path, "clone", "-q", str(origin), str(clone))
    git_in(clone, "config", "user.email", "loop@example.com")
    git_in(clone, "config", "user.name", "loop")
    git_in(clone, "checkout", "-q", "-b", "main")
    (clone / "a.txt").write_text("a\n")
    git_in(clone, "add", "-A")
    git_in(clone, "commit", "-qm", "base")
    git_in(clone, "push", "-q", "-u", "origin", "main")
    monkeypatch.chdir(clone)
    monkeypatch.setattr(approvals, "push_record", REAL_PUSH)
    return clone


def record(repo: Path, rerun: bool) -> dict[str, Any]:
    return {
        "head": git_in(repo, "rev-parse", "HEAD").strip(),
        "tree": git_in(repo, "rev-parse", "HEAD^{tree}").strip(),
        "command": f"{approvals.RERUN_VAR}=1 mise run check" if rerun else "mise run check",
        "exit": 0,
        "env": {approvals.RERUN_VAR: "1"} if rerun else {},
        "time": "2026-01-01T00:00:00Z",
    }


def old_gate_reads(repo: Path, tree: str) -> dict[str, str]:
    """What the gatekeeper before refs/loop/ reads: the `loop-gate/` branches on the tree, as {ref: commit}."""
    out = git_in(repo, "ls-remote", "origin", f"refs/heads/loop-gate/{tree}-*").split()
    return dict(zip(out[1::2], out[::2], strict=True))


def test_a_rerun_record_is_found_by_a_base_gate_reading_loop_gate_branches(repo: Path) -> None:
    rec = record(repo, rerun=True)
    ref = approvals.push_record(rec)
    assert ref.startswith("refs/loop/gate/")
    held = old_gate_reads(repo, rec["tree"])
    assert list(held) == [f"refs/heads/loop-gate/{ref.removeprefix('refs/loop/gate/')}"]
    assert held[next(iter(held))] == git_in(repo, "ls-remote", "origin", ref).split()[0]


def test_a_worker_record_is_not_mirrored(repo: Path) -> None:
    rec = record(repo, rerun=False)
    approvals.push_record(rec)
    assert old_gate_reads(repo, rec["tree"]) == {}


def test_a_refused_mirror_is_said_with_the_bridge_command(
    repo: Path, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    hook = tmp_path / "origin.git" / "hooks" / "pre-receive"
    hook.write_text(
        '#!/bin/sh\nwhile read o n r; do case "$r" in refs/heads/loop-gate/*) exit 1;; esac; done\n'
    )
    hook.chmod(0o755)
    rec = record(repo, rerun=True)
    ref = approvals.push_record(rec)
    out = capsys.readouterr().out
    assert git_in(repo, "ls-remote", "origin", ref).strip()
    assert f"refs/heads/loop-gate/{ref.removeprefix('refs/loop/gate/')}" in out
    assert "git push origin" in out
