"""A thread's checkout outlives the exec limit: the clone runs detached and short execs read its done file, so a clone
longer than one exec still completes and the turn is sent; a left-over folder with no commit is cloned again; a
failed clone sends no turn; an earlier attempt never answers for a later one (#3962)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from test_cloud_verifier import FakeCloud, cv, route_1b  # noqa: F401 - `route_1b` is a fixture

LIMIT = 0.3  # the fake exec's limit, as the VM's 10 s
CLONE = 0.8  # the stub clone's time, longer than one exec


class Vm:
    """command/exec as the thread's VM answers it: bash in a home of its own, killed at LIMIT with exit 124 and no
    output, a process it started detached living on."""

    def __init__(self, home: Path, bin_dir: Path) -> None:
        self.home, self.bin, self.execs, self.limit = home, bin_dir, [], LIMIT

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
                timeout=self.limit,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {"exitCode": 124, "stdout": "", "stderr": ""}
        return {"exitCode": done.returncode, "stdout": done.stdout, "stderr": done.stderr}


def head(path: str | Path) -> str:
    return subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()


@pytest.fixture(scope="module")
def origin(tmp_path_factory) -> tuple[Path, list[str]]:
    """A repo of two commits, built once: the clones only read it."""
    repo = tmp_path_factory.mktemp("origin")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    shas = []
    for n in ("old", "new"):
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", n], check=True)
        shas.append(head(repo))
    return repo, shas


@pytest.fixture
def vm(tmp_path, monkeypatch, origin):
    repo, shas = origin
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(  # `gh repo clone <repo> <dir> -- -q`
        f'#!/bin/bash\necho "cloning $3"\nsleep {CLONE}\n[ "$3" = fails ] && {{ echo "clone: no such repo" >&2; exit 1; }}\n'
        f'exec git clone -q {repo} "$4"\n'
    )
    if not shutil.which("setsid"):  # macOS has none; the VM's Linux does
        (bin_dir / "setsid").write_text(
            "#!/usr/bin/env python3\nimport os, sys\nos.setsid()\nos.execvp(sys.argv[1], sys.argv[1:])\n"
        )
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(cv, "CHECKOUT_POLL", 0.1)
    return Vm(home, bin_dir), shas[-1]


@pytest.mark.slow  # real clones that outlast a real exec limit, waited on in real time (#1610)
def test_a_clone_longer_than_one_exec_completes_through_the_detached_start(vm) -> None:
    rpc, sha = vm
    checkout = cv.thread_checkout(rpc, "t1", "e1", 7, "o/r", sha)
    assert Path(checkout) == (rpc.home / "pr7").resolve() and head(checkout) == sha
    assert len(rpc.execs) > 2  # one start, then several reads


@pytest.mark.slow  # real clones that outlast a real exec limit, waited on in real time (#1610)
def test_a_left_over_folder_with_no_commit_is_cloned_again(vm) -> None:
    rpc, sha = vm
    # what a killed clone leaves
    subprocess.run(["git", "init", "-q", str(rpc.home / "pr7")], check=True)
    assert head(cv.thread_checkout(rpc, "t1", "e1", 7, "o/r", sha)) == sha


@pytest.mark.slow  # real clones that outlast a real exec limit, waited on in real time (#1610)
def test_a_checkout_past_its_limit_names_the_limit(vm, monkeypatch) -> None:
    rpc, sha = vm
    monkeypatch.setattr(cv, "CHECKOUT_LIMIT", 0.3)  # less than the clone takes
    with pytest.raises(cv.Unusable, match="did not finish in 0.3 s: cloning o/r"):
        cv.thread_checkout(rpc, "t1", "e1", 7, "o/r", sha)


@pytest.mark.slow  # real clones that outlast a real exec limit, waited on in real time (#1610)
def test_a_pid_left_behind_that_now_runs_another_process_is_left_alone(vm) -> None:
    rpc, sha = vm
    other = subprocess.Popen(["sleep", "30"])
    try:
        (rpc.home / ".pr7.checkout.pid").write_text(
            f"{other.pid}\n"
        )  # a finished checkout's, reused since
        assert head(cv.thread_checkout(rpc, "t1", "e1", 7, "o/r", sha)) == sha
        assert other.poll() is None
    finally:
        other.kill()


def test_an_earlier_checkout_that_does_not_stop_keeps_the_next_from_starting(
    vm, monkeypatch
) -> None:
    rpc, sha = vm
    rpc.limit = 3.0  # the stop script (two waits, ps calls) must not race the fake exec's 0.3 s cut
    monkeypatch.setattr(cv, "CHECKOUT_STOP", 0.1)
    stuck = subprocess.Popen(  # its arguments name the checkout, as a real attempt's do
        ["bash", "-c", "trap '' TERM; while :; do sleep 0.05; done", "~/.pr7.checkout.old"],
        start_new_session=True,
    )
    try:
        (rpc.home / ".pr7.checkout.pid").write_text(f"{stuck.pid}\n")
        with pytest.raises(cv.Unusable, match=f"pid {stuck.pid}\\) did not stop"):
            cv.thread_checkout(rpc, "t1", "e1", 7, "o/r", sha)
        assert not (rpc.home / "pr7").exists()
    finally:
        os.killpg(stuck.pid, 9)


def test_an_earlier_checkout_left_a_zombie_by_its_stop_lets_the_next_start(vm, monkeypatch) -> None:
    """A VM whose PID 1 never reaps orphans (a claude-cloud VM's) keeps a stopped attempt as a zombie, which `kill -0`
    still finds: a zombie is a stopped process, so the next attempt starts (#4204). Here the test is the parent that
    never reaps it, so the zombie is there on any host."""
    rpc, sha = vm
    monkeypatch.setattr(cv, "CHECKOUT_STOP", 0.1)
    earlier = subprocess.Popen(  # its arguments name the checkout, as a real attempt's do
        ["bash", "-c", "while :; do sleep 0.05; done", "~/.pr7.checkout.old"],
        start_new_session=True,
    )
    try:
        (rpc.home / ".pr7.checkout.pid").write_text(f"{earlier.pid}\n")
        assert head(cv.thread_checkout(rpc, "t1", "e1", 7, "o/r", sha)) == sha
        state = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(earlier.pid)],
            capture_output=True,
            text=True,
            check=False,
        ).stdout
        assert state.startswith("Z")  # stopped, and left unreaped until the wait below
    finally:
        earlier.kill()
        earlier.wait()


@pytest.mark.slow  # real clones that outlast a real exec limit, waited on in real time (#1610)
def test_an_earlier_attempt_that_finishes_late_never_answers_for_the_retry(
    vm, monkeypatch, origin
) -> None:
    rpc, new = vm
    old = origin[1][0]
    monkeypatch.setattr(cv, "CHECKOUT_LIMIT", 0)
    with pytest.raises(cv.Unusable):  # gives up while its clone runs on
        cv.thread_checkout(rpc, "t1", "e1", 7, "o/r", old)
    monkeypatch.setattr(cv, "CHECKOUT_LIMIT", 30)
    assert head(cv.thread_checkout(rpc, "t1", "e1", 7, "o/r", new)) == new
    time.sleep(CLONE)  # the earlier attempt, had it lived, would have finished by now
    # it was stopped: only the retry's done file is there
    assert len(list(rpc.home.glob(".pr7.checkout.*.done"))) == 1


def test_a_done_file_with_no_code_yet_is_never_a_checkout(vm) -> None:
    """A read between a done file's creation and its code: the log's last line is no checkout path."""
    rpc, sha = vm
    real = rpc.call

    def half_written(method: str, params: dict) -> dict:
        cmd = params["command"][-1]
        if "setsid" in cmd:
            own = re.search(r"~/(\.pr7\.checkout\.\w+)\.done", cmd)[1]
            (rpc.home / f"{own}.done").write_text("")
            (rpc.home / f"{own}.log").write_text("clone: no such repo\n")
            return {"exitCode": 0, "stdout": "", "stderr": ""}
        return real(method, params)

    rpc.call = half_written
    with pytest.raises(cv.Unusable, match="failed: clone: no such repo"):
        cv.thread_checkout(rpc, "t1", "e1", 7, "o/r", sha)


@pytest.mark.slow  # real clones that outlast a real exec limit, waited on in real time (#1610)
@pytest.mark.parametrize("repo", ["o/r", "fails"])
def test_a_thread_pass_sends_its_turn_only_after_the_slow_clone_completes(
    repo,
    vm,
    route_1b,  # noqa: F811 - the fixture imported above
    monkeypatch,
    capsys,
) -> None:
    rpc, sha = vm
    _, brief, out = route_1b
    real_run, real_exec = cv.run, cv.thread_exec
    monkeypatch.setattr(
        cv,
        "run",
        lambda *a, **k: (
            subprocess.CompletedProcess(a, 0, f"{sha} {repo} feat/pr\n", "")
            if a[:3] == ("gh", "pr", "view")
            else real_run(*a, **k)
        ),
    )
    monkeypatch.setattr(  # the checkout runs in the VM's bash; the rest is the fake endpoint's
        cv,
        "thread_exec",
        lambda r, t, e, cmd: real_exec(rpc if ".checkout." in cmd else r, t, e, cmd),
    )
    fake = FakeCloud("Head: abc123\nVERDICT: 0 blocker\nSATISFIED: yes\n")
    monkeypatch.setattr(cv, "WS_URL", fake.url)
    code = cv.main(["thread", "--pr", "1", "--brief", str(brief)])
    if repo == "fails":
        assert code != 0 and "turn/addUserMessage" not in fake.seen and not out.exists()
        assert "clone: no such repo" in capsys.readouterr().err
    else:
        assert code == 0 and "turn/addUserMessage" in fake.seen and head(rpc.home / "pr1") == sha
