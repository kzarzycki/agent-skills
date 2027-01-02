"""#5834: loop-refs.yml fetches parentless gate-record/event commits without --depth=1 so shared repos stay non-shallow."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from approvals_repos import git_in

ROOT = Path(__file__).resolve().parents[2]
SHIPPED_LOOP_REFS = ROOT / "gatekeeper" / "skills" / "gatekeeper" / "loop-refs.yml"
WORKFLOW_LOOP_REFS = ROOT / ".github" / "workflows" / "loop-refs.yml"
FETCH_LINE_RE = re.compile(r"git\s+fetch\b[^\n;&|]*")


def _extract_fetch_commands(path: Path) -> list[str]:
    return [line.strip() for line in FETCH_LINE_RE.findall(path.read_text(encoding="utf-8"))]


def _make_parentless_commit(bare: Path, tmp_path: Path, message: str, ref: str) -> str:
    work = tmp_path / f"mk-{ref.replace('/', '_')}"
    work.mkdir(parents=True, exist_ok=True)
    git_in(work, "init", "-q")
    git_in(work, "config", "user.name", "Test")
    git_in(work, "config", "user.email", "test@example.com")
    (work / "event.json").write_text('{"at":"2027-01-01T00:00:00Z","seq":1}\n', encoding="utf-8")
    git_in(work, "add", "event.json")
    git_in(work, "commit", "-q", "-m", message)
    sha = git_in(work, "rev-parse", "HEAD").strip()
    git_in(work, "push", "-q", str(bare), f"{sha}:{ref}")
    return sha


def test_loop_refs_has_no_depth_one_fetch_for_shallow_safety() -> None:
    for path in (SHIPPED_LOOP_REFS, WORKFLOW_LOOP_REFS):
        fetches = _extract_fetch_commands(path)
        assert fetches, f"expected git fetch commands in {path}"
        for cmd in fetches:
            assert "--depth" not in cmd, f"unexpected --depth flag in {path}: {cmd}"


def test_fetching_parentless_gate_record_commit_stays_non_shallow(tmp_path: Path) -> None:
    origin = tmp_path / "origin.git"
    origin.mkdir()
    git_in(origin, "init", "-q", "--bare")

    sha = _make_parentless_commit(
        origin, tmp_path, "gate record\n\nWhen: 2027-01-01T00:00:00Z\n", "refs/heads/loop-gate/abc"
    )
    existing = _make_parentless_commit(
        origin, tmp_path, "existing record\n\nWhen: 2026-12-31T00:00:00Z\n", "refs/loop/gate/abc"
    )

    clone = tmp_path / "clone"
    clone.mkdir()
    git_in(clone, "init", "-q")
    git_in(clone, "remote", "add", "origin", str(origin))

    # Fetch using the same flags as loop-refs.yml (no --depth=1).
    for target in (sha, existing):
        res = subprocess.run(
            ["git", "fetch", "-q", "--no-tags", "origin", target],
            cwd=clone,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, res.stderr
        shallow = git_in(clone, "rev-parse", "--is-shallow-repository").strip()
        assert shallow == "false", f"fetching {target} marked repository shallow"

    # Sanity check: restoring --depth=1 on a parentless fetch marks a fresh repo shallow.
    shallow_clone = tmp_path / "shallow_clone"
    shallow_clone.mkdir()
    git_in(shallow_clone, "init", "-q")
    git_in(shallow_clone, "remote", "add", "origin", str(origin))
    git_in(shallow_clone, "fetch", "-q", "--no-tags", "--depth=1", "origin", sha)
    assert git_in(shallow_clone, "rev-parse", "--is-shallow-repository").strip() == "true"
