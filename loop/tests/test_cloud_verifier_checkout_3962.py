"""A thread's checkout outlives the exec limit: the clone runs detached and short execs read its done file, so a clone
longer than one exec still completes; a left-over folder with no commit is cloned again (#3962)."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/engineering-loop/scripts/cloud_verifier.py"
SPEC = importlib.util.spec_from_file_location("cloud_verifier_3962", SCRIPT)
assert SPEC and SPEC.loader
cv = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cv)

LIMIT = 1.0  # the fake exec's limit, as the VM's 10 s


class Vm:
    """command/exec as the thread's VM answers it: bash in a home of its own, killed at LIMIT with exit 124 and no
    output, a process it started detached living on."""

    def __init__(self, home: Path, bin_dir: Path) -> None:
        self.home, self.bin, self.execs = home, bin_dir, []

    def call(self, method: str, params: dict) -> dict:
        assert method == "command/exec"
        self.execs.append(params["command"][-1])
        env = os.environ | {"HOME": str(self.home), "PATH": f"{self.bin}:{os.environ['PATH']}"}
        try:
            done = subprocess.run(
                params["command"],
                capture_output=True,
                text=True,
                env=env,
                timeout=LIMIT,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {"exitCode": 124, "stdout": "", "stderr": ""}
        return {"exitCode": done.returncode, "stdout": done.stdout, "stderr": done.stderr}


@pytest.fixture
def vm(tmp_path, monkeypatch):
    origin = tmp_path / "origin"
    origin.mkdir()
    git = ["git", "-C", str(origin), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q", str(origin)], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "head"], check=True)
    sha = subprocess.run(
        [*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"  # `gh repo clone <repo> <dir> -- -q`, slower than one exec
    gh.write_text(
        f'#!/bin/bash\nsleep 2\n[ "$3" = fails ] && {{ echo "clone: no such repo" >&2; exit 1; }}\n'
        f'exec git clone -q {origin} "$4"\n'
    )
    if not shutil.which("setsid"):  # macOS has none; the VM's Linux does
        (bin_dir / "setsid").write_text('#!/bin/bash\nexec "$@"\n')
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(cv, "CHECKOUT_POLL", 0.2)
    return Vm(home, bin_dir), sha


def test_a_clone_longer_than_one_exec_completes_through_the_detached_start(vm) -> None:
    rpc, sha = vm
    checkout = cv.thread_checkout(rpc, "t1", "e1", 7, "o/r", sha)
    assert Path(checkout) == (rpc.home / "pr7").resolve()
    assert (
        subprocess.run(
            ["git", "-C", checkout, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        == sha
    )
    assert len(rpc.execs) > 2  # one start, then several reads


def test_a_left_over_folder_with_no_commit_is_cloned_again(vm) -> None:
    rpc, sha = vm
    subprocess.run(
        ["git", "init", "-q", str(rpc.home / "pr7")], check=True
    )  # what a killed clone leaves
    checkout = cv.thread_checkout(rpc, "t1", "e1", 7, "o/r", sha)
    assert (
        subprocess.run(
            ["git", "-C", checkout, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        == sha
    )


def test_a_failed_clone_reports_its_log(vm) -> None:
    rpc, sha = vm
    with pytest.raises(cv.Unusable, match="checkout of .* failed: .*clone: no such repo"):
        cv.thread_checkout(rpc, "t1", "e1", 7, "fails", sha)


def test_a_checkout_past_its_limit_names_the_limit(vm, monkeypatch) -> None:
    rpc, sha = vm
    monkeypatch.setattr(cv, "CHECKOUT_LIMIT", 0)
    with pytest.raises(cv.Unusable, match="did not finish in 0 s"):
        cv.thread_checkout(rpc, "t1", "e1", 7, "o/r", sha)
