"""The workflow that moves a cloud session's loop-gate/ and loop-event/ branches to their refs/loop/ names (#2821,
#3712, .github/workflows/loop-refs.yml): triggered on schedule + workflow_dispatch from the default branch (since
orphan event/gate commits carry no workflow file and event commits say `[skip ci]`), holding the one write token,
sweeping all three prefixes while preserving independent-rerun gate branches (`LOOP_RERUN`), and deleting moved
branches with a lease. Its shell step is run here for real, against a local origin."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "loop-refs.yml"


def workflow() -> dict[str, Any]:
    return yaml.safe_load(WORKFLOW.read_text())


def test_it_runs_on_schedule_and_workflow_dispatch_with_the_write_token() -> None:
    found = workflow()
    triggers = found[True]  # PyYAML reads the key `on` as True
    assert triggers.get("schedule")
    assert "workflow_dispatch" in triggers
    assert "push" not in triggers
    assert found["permissions"] == {"contents": "write"}
    [job] = found["jobs"].values()
    assert job["timeout-minutes"] == 5
    assert [one.get("uses", "").split("@")[0] for one in job["steps"]] == [""]
    assert "${{" not in job["steps"][0]["run"]
    assert found["concurrency"] == {
        "group": "loop-refs-sweep",
        "cancel-in-progress": False,
    }


def git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=env
    ).stdout


@pytest.mark.parametrize(
    ("branch", "dest"),
    [
        ("loop-gate/abc-123", "refs/loop/gate/abc-123"),
        ("loop-event/lead/feat/x", "refs/loop/lead/feat/x"),
        ("claude/loop-event/verifier/feat/x", "refs/loop/verifier/feat/x"),
    ],
)
def test_each_branch_moves_to_its_ref_and_is_deleted(
    tmp_path: Path, branch: str, dest: str
) -> None:
    origin, clone, sweeper = tmp_path / "origin.git", tmp_path / "clone", tmp_path / "sweeper"
    git(tmp_path, "init", "-q", "--bare", str(origin))
    git(tmp_path, "init", "-q", str(clone))
    git(clone, "remote", "add", "origin", str(origin))
    git(tmp_path, "init", "-q", str(sweeper))
    git(sweeper, "remote", "add", "origin", str(origin))
    ident = ["-c", "user.name=t", "-c", "user.email=t@invalid"]
    git(clone, *ident, "commit", "-q", "--allow-empty", "-m", "loop event [skip ci]")
    sha = git(clone, "rev-parse", "HEAD").strip()
    git(clone, *ident, "commit", "-q", "--allow-empty", "-m", "loop event beat 2 [skip ci]")
    newer = git(clone, "rev-parse", "HEAD").strip()
    script = next(s for s in workflow()["jobs"]["move"]["steps"] if "run" in s)["run"]

    git(clone, "push", "-q", "--force", "origin", f"{sha}:refs/heads/{branch}")
    subprocess.run(["bash", "-c", script], cwd=sweeper, check=True, env=os.environ)
    assert git(origin, "rev-parse", dest).strip() == sha
    assert git(origin, "for-each-ref", "--format=%(refname)", "refs/heads/") == ""

    # a later beat of the same event: the branch again, a newer commit, the ref replaced
    git(clone, "push", "-q", "origin", f"{newer}:refs/heads/{branch}")
    subprocess.run(["bash", "-c", script], cwd=sweeper, check=True, env=os.environ)
    assert git(origin, "rev-parse", dest).strip() == newer
    assert git(origin, "for-each-ref", "--format=%(refname)", "refs/heads/") == ""


def test_sweep_preserves_rerun_gate_branches_and_handles_empty_origin(tmp_path: Path) -> None:
    """#3712 / #4152: independent-rerun records (`LOOP_RERUN` in Env:) stay as branches; sweeping an origin
    with no matching branches exits 0."""
    origin, clone, sweeper = tmp_path / "origin.git", tmp_path / "clone", tmp_path / "sweeper"
    git(tmp_path, "init", "-q", "--bare", str(origin))
    git(tmp_path, "init", "-q", str(clone))
    git(clone, "remote", "add", "origin", str(origin))
    git(tmp_path, "init", "-q", str(sweeper))
    git(sweeper, "remote", "add", "origin", str(origin))
    script = next(s for s in workflow()["jobs"]["move"]["steps"] if "run" in s)["run"]

    # Empty origin: no-op exit 0
    subprocess.run(["bash", "-c", script], cwd=sweeper, check=True, env=os.environ)

    ident = ["-c", "user.name=t", "-c", "user.email=t@invalid"]
    git(
        clone,
        *ident,
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        'gate pass\n\nEnv: {"LOOP_RERUN": "1"}\n',
    )
    rerun_sha = git(clone, "rev-parse", "HEAD").strip()
    rerun_branch = "loop-gate/deadbeef-111122223333"
    git(clone, "push", "-q", "origin", f"{rerun_sha}:refs/heads/{rerun_branch}")

    git(clone, *ident, "commit", "-q", "--allow-empty", "-m", "regular event [skip ci]")
    event_sha = git(clone, "rev-parse", "HEAD").strip()
    event_branch = "loop-event/lead/feat/y"
    git(clone, "push", "-q", "origin", f"{event_sha}:refs/heads/{event_branch}")

    subprocess.run(["bash", "-c", script], cwd=sweeper, check=True, env=os.environ)
    assert git(origin, "rev-parse", "refs/loop/lead/feat/y").strip() == event_sha
    assert git(origin, "for-each-ref", "--format=%(refname)", "refs/heads/") == (
        f"refs/heads/{rerun_branch}\n"
    )
