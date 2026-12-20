"""heavy behind the real gatekeeper (#4757): two `gatekeeper.py local-ci --record` runs on one host, each in a checkout
of its own, run their gates behind GATEKEEPER_RUN_PREFIX naming heavy, and with `queue.slots: 1` the second gate starts
only once the first has ended."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HEAVY = ROOT / "resources" / "skills" / "agent-limits" / "scripts" / "heavy.py"
GATEKEEPER = ROOT / "gatekeeper" / "skills" / "gatekeeper" / "scripts" / "gatekeeper.py"

GATE = """import pathlib, sys, time
marks = pathlib.Path(sys.argv[1])
(marks / "started").touch()
for _ in range(1200):
    if (marks / "go").exists():
        break
    time.sleep(0.05)
"""


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


def checkout(tmp_path: Path, name: str) -> tuple[Path, Path]:
    """A repo with a bare origin, whose gate marks `started` and holds until `go` appears in a folder outside it."""
    repo, marks = tmp_path / name, tmp_path / f"{name}-marks"
    repo.mkdir()
    marks.mkdir()
    (repo / "gate.py").write_text(GATE)
    (repo / ".gatekeeper.yml").write_text(f"checks:\n  gate: {sys.executable} gate.py {marks}\n")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", name)
    origin = tmp_path / f"{name}-origin.git"
    git(tmp_path, "init", "-q", "--bare", str(origin))
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-q", "origin", "main")
    return repo, marks


def wait_for(path: Path, seconds: float = 60.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if path.exists():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def host(tmp_path: Path) -> dict[str, str]:
    """One host: a home with `queue.slots: 1`, a shared cache, the prefix agent-limits would export, and no git
    config of the developer's."""
    home = tmp_path / "home"
    (home / ".agents").mkdir(parents=True)
    (home / ".agents" / "resources.yml").write_text("queue:\n  slots: 1\n")
    gitconfig = tmp_path / "gitconfig"
    gitconfig.touch()
    drop = (
        "GATEKEEPER_RUN_PREFIX",
        "LOOP_HEAVY_ADMITTED",
        "LOOP_GATE_SLOT_HELD",
        "LOOP_HEAVY_LOCK",
        "GIT_DIR",
    )
    return {
        **{k: v for k, v in os.environ.items() if k not in drop},
        "HOME": str(home),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "GIT_CONFIG_GLOBAL": str(gitconfig),
        "GIT_CONFIG_NOSYSTEM": "1",
        "RESOURCES_SELF_CGROUP": str(tmp_path / "no-cgroup"),
        "GATEKEEPER_RUN_PREFIX": f"{sys.executable} {HEAVY}",
    }


def local_ci(repo: Path, env: dict[str, str]) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, str(GATEKEEPER), "local-ci", "--record"],
        cwd=repo,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )


def test_queue_two_gatekeeper_gates_on_one_host_share_one_slot(
    tmp_path: Path, host: dict[str, str]
) -> None:
    (first, first_marks), (second, second_marks) = checkout(tmp_path, "a"), checkout(tmp_path, "b")
    one = local_ci(first, host)
    runs = [one]
    try:
        assert wait_for(first_marks / "started"), "the first gate never started"
        two = local_ci(second, host)
        runs.append(two)
        time.sleep(2.0)
        assert not (second_marks / "started").exists(), (
            "the second gate ran while the only slot was held"
        )
        (first_marks / "go").touch()
        out_one, _ = one.communicate(timeout=120)
        assert one.returncode == 0, out_one
        assert wait_for(second_marks / "started"), "the second gate never got the slot"
        (second_marks / "go").touch()
        out_two, _ = two.communicate(timeout=120)
        assert two.returncode == 0, out_two
    finally:
        for run in runs:
            if run.poll() is None:
                os.killpg(run.pid, 9)
    assert "heavy: waiting for a host slot (queue.slots 1, all held)" in out_two
    for repo in (first, second):
        records = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
        assert list((records / "approvals" / "local-ci").glob("*.json")), (
            f"{repo.name} recorded no pass"
        )


def test_queue_off_a_gatekeeper_gate_behind_heavy_runs_at_once(
    tmp_path: Path, host: dict[str, str]
) -> None:
    (Path(host["HOME"]) / ".agents" / "resources.yml").unlink()
    repo, marks = checkout(tmp_path, "solo")
    (marks / "go").touch()
    done = subprocess.run(
        [sys.executable, str(GATEKEEPER), "local-ci", "--record"],
        cwd=repo,
        env=host,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "waiting" not in done.stdout + done.stderr
    assert not (tmp_path / "cache" / "gatekeeper").exists()
