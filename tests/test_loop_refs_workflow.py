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
PACK_WORKFLOW = (
    Path(__file__).resolve().parents[1] / "gatekeeper" / "skills" / "gatekeeper" / "loop-refs.yml"
)


def workflow() -> dict[str, Any]:
    return yaml.safe_load(WORKFLOW.read_text())


def test_the_pack_ships_the_same_loop_refs_workflow() -> None:
    """#4152: gatekeeper ships loop-refs.yml identical to the repo's own workflow."""
    assert PACK_WORKFLOW.is_file()
    assert PACK_WORKFLOW.read_text() == WORKFLOW.read_text()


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


def _commit_event(clone: Path, at: str, state: str) -> str:
    (clone / "event.json").write_text(f'{{"at": "{at}", "state": "{state}"}}\n')
    git(clone, "add", "event.json")
    git(
        clone,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@invalid",
        "commit",
        "-q",
        "-m",
        f"loop event {state} [skip ci]",
    )
    return git(clone, "rev-parse", "HEAD").strip()


def test_sweep_never_overwrites_newer_ref_with_stale_fallback(tmp_path: Path) -> None:
    """#3712: a stale fallback branch must not overwrite a newer refs/loop/ event (or newer sibling fallback)."""
    origin, clone, sweeper = tmp_path / "origin.git", tmp_path / "clone", tmp_path / "sweeper"
    git(tmp_path, "init", "-q", "--bare", str(origin))
    git(tmp_path, "init", "-q", str(clone))
    git(clone, "remote", "add", "origin", str(origin))
    git(tmp_path, "init", "-q", str(sweeper))
    git(sweeper, "remote", "add", "origin", str(origin))
    script = next(s for s in workflow()["jobs"]["move"]["steps"] if "run" in s)["run"]

    older = _commit_event(clone, "2026-01-01T00:00:01Z", "waiting")
    newer = _commit_event(clone, "2026-01-01T00:05:00Z", "ok")

    # Case 1: refs/loop/ already holds newer; stale loop-event/ branch is dropped without overwriting
    git(clone, "push", "-q", "origin", f"{newer}:refs/loop/lead/x")
    git(clone, "push", "-q", "origin", f"{older}:refs/heads/loop-event/lead/x")
    subprocess.run(["bash", "-c", script], cwd=sweeper, check=True, env=os.environ)
    assert git(origin, "rev-parse", "refs/loop/lead/x").strip() == newer
    assert git(origin, "for-each-ref", "--format=%(refname)", "refs/heads/") == ""

    # Case 2: claude/loop-event/ (newer) and loop-event/ (older) both present in one sweep
    git(clone, "push", "-q", "origin", f"{newer}:refs/heads/claude/loop-event/lead/y")
    git(clone, "push", "-q", "origin", f"{older}:refs/heads/loop-event/lead/y")
    subprocess.run(["bash", "-c", script], cwd=sweeper, check=True, env=os.environ)
    assert git(origin, "rev-parse", "refs/loop/lead/y").strip() == newer
    assert git(origin, "for-each-ref", "--format=%(refname)", "refs/heads/") == ""


def test_sweep_leaves_branch_that_moved_mid_sweep_intact(tmp_path: Path) -> None:
    """#3712: if a branch advances while the sweep is pushing to refs/loop/, --force-with-lease keeps it."""
    origin, clone, sweeper = tmp_path / "origin.git", tmp_path / "clone", tmp_path / "sweeper"
    git(tmp_path, "init", "-q", "--bare", str(origin))
    git(tmp_path, "init", "-q", str(clone))
    git(clone, "remote", "add", "origin", str(origin))
    git(tmp_path, "init", "-q", str(sweeper))
    git(sweeper, "remote", "add", "origin", str(origin))
    script = next(s for s in workflow()["jobs"]["move"]["steps"] if "run" in s)["run"]

    first = _commit_event(clone, "2026-01-01T00:00:01Z", "working")
    second = _commit_event(clone, "2026-01-01T00:01:00Z", "done")
    branch = "loop-event/lead/race"
    git(clone, "push", "-q", "origin", f"{first}:refs/heads/{branch}")
    # Make second reachable in origin so the update hook can advance the branch to it during the ref push
    git(clone, "push", "-q", "origin", f"{second}:refs/tags/race-second")

    hook = origin / "hooks" / "update"
    hook.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "refs/loop/lead/race" ]; then\n'
        f"  git update-ref refs/heads/{branch} {second}\n"
        "fi\n"
        "exit 0\n"
    )
    hook.chmod(0o755)

    subprocess.run(["bash", "-c", script], cwd=sweeper, check=True, env=os.environ)
    # The branch advanced to `second` during the ref push, so the lease-guarded delete left it intact
    assert git(origin, "rev-parse", f"refs/heads/{branch}").strip() == second


def test_sweep_fails_on_unreachable_origin_and_isolates_per_branch_errors(tmp_path: Path) -> None:
    """#3712: failed ls-remote exits non-zero; one un-movable branch does not block later branches."""
    origin, clone, sweeper = tmp_path / "origin.git", tmp_path / "clone", tmp_path / "sweeper"
    git(tmp_path, "init", "-q", "--bare", str(origin))
    git(tmp_path, "init", "-q", str(clone))
    git(clone, "remote", "add", "origin", str(origin))
    git(tmp_path, "init", "-q", str(sweeper))
    git(sweeper, "remote", "add", "origin", str(origin))
    script = next(s for s in workflow()["jobs"]["move"]["steps"] if "run" in s)["run"]

    # Unreachable origin must fail non-zero
    bad = tmp_path / "bad"
    git(tmp_path, "init", "-q", str(bad))
    git(bad, "remote", "add", "origin", str(tmp_path / "does-not-exist.git"))
    assert (
        subprocess.run(["bash", "-c", script], cwd=bad, env=os.environ, check=False).returncode != 0
    )

    # Ref name conflict on `lead/a/sub` (when `refs/loop/lead/a` exists) must not stop `lead/z`
    sha = _commit_event(clone, "2026-01-01T00:00:01Z", "working")
    git(clone, "push", "-q", "origin", f"{sha}:refs/loop/lead/a")
    git(clone, "push", "-q", "origin", f"{sha}:refs/heads/loop-event/lead/a/sub")
    git(clone, "push", "-q", "origin", f"{sha}:refs/heads/loop-event/lead/z")
    res = subprocess.run(["bash", "-c", script], cwd=sweeper, env=os.environ, check=False)
    assert res.returncode != 0
    assert git(origin, "rev-parse", "refs/loop/lead/z").strip() == sha
    assert "refs/heads/loop-event/lead/z" not in git(
        origin, "for-each-ref", "--format=%(refname)", "refs/heads/"
    )


def _setup(tmp_path: Path) -> tuple[Path, Path, Path, str]:
    origin, clone, sweeper = tmp_path / "origin.git", tmp_path / "clone", tmp_path / "sweeper"
    git(tmp_path, "init", "-q", "--bare", str(origin))
    git(tmp_path, "init", "-q", str(clone))
    git(clone, "remote", "add", "origin", str(origin))
    git(tmp_path, "init", "-q", str(sweeper))
    git(sweeper, "remote", "add", "origin", str(origin))
    script = next(s for s in workflow()["jobs"]["move"]["steps"] if "run" in s)["run"]
    return origin, clone, sweeper, script


def _commit_seq(clone: Path, at: str, seq: int) -> str:
    (clone / "event.json").write_text(f'{{"at": "{at}", "seq": {seq}, "state": "waiting"}}\n')
    git(clone, "add", "event.json")
    git(
        clone,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@invalid",
        "commit",
        "-q",
        "-m",
        f"loop event {seq} [skip ci]",
    )
    return git(clone, "rev-parse", "HEAD").strip()


def test_same_second_tie_ranks_by_higher_seq(tmp_path: Path) -> None:
    """#4270: two events in one second: the higher seq wins, as the event reader ranks them."""
    origin, clone, sweeper, script = _setup(tmp_path)
    at = "2026-01-01T00:00:01Z"
    low, high = _commit_seq(clone, at, 3), _commit_seq(clone, at, 7)

    # the ref holds the higher seq: the branch with the lower one is dropped
    git(clone, "push", "-q", "origin", f"{high}:refs/loop/lead/a")
    git(clone, "push", "-q", "origin", f"{low}:refs/heads/loop-event/lead/a")
    subprocess.run(["bash", "-c", script], cwd=sweeper, check=True, env=os.environ)
    assert git(origin, "rev-parse", "refs/loop/lead/a").strip() == high
    assert git(origin, "for-each-ref", "--format=%(refname)", "refs/heads/") == ""

    # the branch holds the higher seq: it replaces the ref
    git(clone, "push", "-q", "origin", f"{low}:refs/loop/lead/b")
    git(clone, "push", "-q", "origin", f"{high}:refs/heads/loop-event/lead/b")
    subprocess.run(["bash", "-c", script], cwd=sweeper, check=True, env=os.environ)
    assert git(origin, "rev-parse", "refs/loop/lead/b").strip() == high
    assert git(origin, "for-each-ref", "--format=%(refname)", "refs/heads/") == ""


def test_the_move_leases_the_destination_tip_it_read(tmp_path: Path) -> None:
    """#4270: an event written to refs/loop/ after the sweep read it is not overwritten."""
    origin, clone, sweeper, script = _setup(tmp_path)
    old = _commit_seq(clone, "2026-01-01T00:00:01Z", 1)
    mid = _commit_seq(clone, "2026-01-01T00:00:02Z", 2)
    newest = _commit_seq(clone, "2026-01-01T00:00:03Z", 3)
    git(clone, "push", "-q", "origin", f"{old}:refs/loop/lead/c")
    git(clone, "push", "-q", "origin", f"{mid}:refs/heads/loop-event/lead/c")
    git(clone, "push", "-q", "origin", f"{newest}:refs/tags/newest")

    # a git that, once the sweep has read the destination, lets a newer event land there
    real = subprocess.run(
        ["which", "git"], capture_output=True, text=True, check=True
    ).stdout.strip()
    shim = tmp_path / "bin" / "git"
    shim.parent.mkdir()
    shim.write_text(
        f'#!/bin/bash\n{real} "$@"\ncode=$?\n'
        'if [ "$1 $2 $3" = "ls-remote origin refs/loop/lead/c" ]; then\n'
        f"  {real} --git-dir={origin} update-ref refs/loop/lead/c {newest}\n"
        "fi\nexit $code\n"
    )
    shim.chmod(0o755)
    env = {**os.environ, "PATH": f"{shim.parent}:{os.environ['PATH']}"}

    res = subprocess.run(["bash", "-c", script], cwd=sweeper, env=env, check=False)
    assert res.returncode != 0
    assert git(origin, "rev-parse", "refs/loop/lead/c").strip() == newest
    # the branch is kept for the next sweep
    assert git(origin, "rev-parse", "refs/heads/loop-event/lead/c").strip() == mid


def test_a_permanently_refused_push_fails_the_run(tmp_path: Path) -> None:
    """#4270: a destination or delete the remote refuses for good fails the run, not exits green."""
    origin, clone, sweeper, script = _setup(tmp_path)
    sha = _commit_seq(clone, "2026-01-01T00:00:01Z", 1)
    hook = origin / "hooks" / "update"
    hook.chmod(0o755) if hook.exists() else None

    # the delete is refused
    git(clone, "push", "-q", "origin", f"{sha}:refs/heads/loop-event/lead/d")
    hook.write_text(
        '#!/bin/sh\nif [ "$1" = "refs/heads/loop-event/lead/d" ]; then echo refused >&2; exit 1; fi\nexit 0\n'
    )
    hook.chmod(0o755)
    res = subprocess.run(["bash", "-c", script], cwd=sweeper, env=os.environ, check=False)
    assert res.returncode != 0
    assert git(origin, "rev-parse", "refs/loop/lead/d").strip() == sha

    # the destination is refused
    hook.write_text(
        '#!/bin/sh\ncase "$1" in refs/loop/lead/e) echo refused >&2; exit 1;; esac\nexit 0\n'
    )
    git(clone, "push", "-q", "origin", f"{sha}:refs/heads/loop-event/lead/e")
    res = subprocess.run(["bash", "-c", script], cwd=sweeper, env=os.environ, check=False)
    assert res.returncode != 0
    assert git(origin, "rev-parse", "refs/heads/loop-event/lead/e").strip() == sha


def test_the_script_has_no_piped_grep_quiet() -> None:
    """#4270: SC2337, `grep -q` on a pipe under pipefail, fails actionlint."""
    import re

    script = next(s for s in workflow()["jobs"]["move"]["steps"] if "run" in s)["run"]
    assert not re.search(r"\|\s*grep\s+-\w*q", script)


def test_the_header_states_the_branch_scope_and_the_schedule_cost() -> None:
    """#4270: the header names the swept claude/ branches, the rest left alone, and the monthly run count."""
    header = WORKFLOW.read_text().split("\non:", 1)[0]
    assert "`claude/loop-event/*`" in header
    assert "every other `claude/*` branch" in header and "left untouched" in header
    assert "2,900 times a month" in header and "private repository" in header
