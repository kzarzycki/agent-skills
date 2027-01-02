"""#5834: bootstrap missing installed packs in fresh worktrees before local-ci runs and records step proofs."""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path
from typing import Any

import pytest
import yaml
from approvals_harness import approvals
from approvals_repos import git_in

TOOL_DIR = ".agents/skills/gatekeeper"
TOOL_REL = ".agents/skills/gatekeeper/scripts/tool.py"
TOOL_BYTES = b"print('ok')\n"


def _sha(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def _lock_yaml(files: dict[str, bytes]) -> str:
    dep: dict[str, Any] = {
        "repo_url": "kzarzycki/agent-skills",
        "virtual_path": "gatekeeper",
        "deployed_files": sorted({TOOL_DIR, *files}),
        "deployed_file_hashes": {path: _sha(data) for path, data in files.items()},
    }
    return yaml.safe_dump({"lockfile_version": "4", "dependencies": [dep]})


def _init_repo_with_lock(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git_in(repo, "init", "-q", "-b", "main")
    git_in(repo, "config", "user.name", "Test")
    git_in(repo, "config", "user.email", "test@example.com")
    (repo / ".gitignore").write_text(".agents/\napm_modules/\n", encoding="utf-8")
    (repo / "apm.lock.yaml").write_text(_lock_yaml({TOOL_REL: TOOL_BYTES}), encoding="utf-8")
    git_in(repo, "add", ".gitignore", "apm.lock.yaml")
    git_in(repo, "commit", "-q", "-m", "init")
    return repo


def test_fresh_worktree_copies_packs_from_sibling_worktree(tmp_path: Path) -> None:
    main = _init_repo_with_lock(tmp_path)
    tool_main = main / TOOL_REL
    tool_main.parent.mkdir(parents=True)
    tool_main.write_bytes(TOOL_BYTES)

    fresh = tmp_path / "fresh"
    git_in(main, "worktree", "add", "-q", "--detach", str(fresh), "HEAD")
    assert not (fresh / ".agents").exists()

    approvals.ensure_worktree_packs(fresh)

    assert (fresh / TOOL_REL).read_bytes() == TOOL_BYTES


def test_fresh_worktree_bootstraps_packs_via_install_script_when_no_sibling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _init_repo_with_lock(tmp_path)
    script = repo / "scripts" / "_install_packs.sh"
    script.parent.mkdir(parents=True)
    script.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        f"mkdir -p {Path(TOOL_REL).parent.as_posix()}\n"
        f"printf %s \"print('ok')\" > {TOOL_REL}\n"
        f"printf '\\n' >> {TOOL_REL}\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", os.environ.get("PATH", "/usr/bin:/bin"))

    assert not (repo / ".agents").exists()
    approvals.ensure_worktree_packs(repo)

    assert (repo / TOOL_REL).read_bytes() == TOOL_BYTES


def test_run_local_ci_bootstraps_worktree_packs_before_running_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _init_repo_with_lock(tmp_path)
    calls: list[str] = []

    monkeypatch.setattr(approvals, "checkout_state", lambda: ("abc123", ""))
    monkeypatch.setattr(approvals, "deepened", lambda _pr: None)
    monkeypatch.setattr(approvals, "toplevel", lambda: repo)
    monkeypatch.setattr(approvals, "ensure_worktree_packs", lambda p: calls.append(f"packs:{p}"))
    monkeypatch.setattr(approvals, "git", lambda *_a, **_k: "tree123\n")
    monkeypatch.setattr(approvals, "gate_branch", lambda: "main")
    monkeypatch.setattr(approvals, "gate_event", lambda *_a, **_k: None)
    monkeypatch.setattr(
        approvals,
        "run_steps",
        lambda *_a, **_k: (
            calls.append("steps"),
            {
                "code": 0,
                "step": None,
                "changed": "",
                "records": [
                    {
                        "head": "abc123",
                        "tree": "tree123",
                        "command": "echo a",
                        "exit": 0,
                        "env": {},
                        "time": "2027-01-01T00:00:00Z",
                        "host": "h",
                        "runner": "linux",
                        "seconds": 0,
                        "step": "a",
                    }
                ],
                "ran": ["a"],
                "left": [],
            },
        )[1],
    )
    monkeypatch.setattr(approvals, "whole", lambda recs, _p, tree: {"tree": tree, "steps": recs})

    result = approvals.run_local_ci(None, None)

    assert calls == [f"packs:{repo}", "steps"]
    assert result["tree"] == "tree123"
    assert [r["step"] for r in result["steps"]] == ["a"]


def test_local_ci_worktree_publishes_multi_step_records_independently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pushed: list[tuple[dict[str, Any], bool]] = []
    step_records = [
        {"tree": "t1", "command": "cmd-a", "step": "a", "exit": 0},
        {"tree": "t1", "command": "cmd-b", "step": "b", "exit": 0},
    ]

    monkeypatch.setattr(approvals, "checkout_state", lambda: ("head1", ""))
    monkeypatch.setattr(approvals, "refuse_changes", lambda: None)
    monkeypatch.setattr(approvals, "gate_plan", lambda *_a, **_k: [])
    monkeypatch.setattr(
        approvals, "run_local_ci", lambda *_a, **_k: {"tree": "t1", "steps": step_records}
    )
    monkeypatch.setattr(approvals, "local_ci_dir", lambda: tmp_path)
    monkeypatch.setattr(
        approvals,
        "publish",
        lambda _head, rec, show=True: pushed.append((rec, show)),
    )

    token = approvals.ASKED.set(("a", "b"))
    try:
        rc = approvals.local_ci(None)
    finally:
        approvals.ASKED.reset(token)

    assert rc == 0
    assert len(pushed) == 1
    payload, show = pushed[0]
    assert show is False
    assert [s["step"] for s in payload["steps"]] == ["a", "b"]
