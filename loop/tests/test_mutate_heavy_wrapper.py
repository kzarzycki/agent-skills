"""mutate.py under the host's heavy wrapper (#4239): a wrapper that refuses admission before the test command starts
(a busy `flock -n`) is never a kill, and a refusal while a patch is applied restores the tree before mutate exits."""

from __future__ import annotations

import fcntl
import os
import shlex
import shutil
import signal
import sys
from pathlib import Path

import pytest
from test_mutate import MODULE, TESTS, clean, log, mutate, patch, policy, repo  # noqa: F401

# the shell commands a mutate run starts, so no test here depends on a fast host
pytestmark = pytest.mark.slow


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home of its own, whose ~/.agents/loop.local.yml a test writes, and no wrapped run above this one."""
    home = tmp_path / "home"
    (home / ".agents").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("LOOP_HEAVY_WRAPPED", raising=False)
    return home


def wrap(host: Path, script: Path, body: str) -> Path:
    script.write_text(body)
    script.chmod(0o755)
    (host / ".agents" / "loop.local.yml").write_text(f'host:\n  heavy_wrapper: "{script}"\n')
    return script


# refuses admission, as a busy `flock -n <lock>` does, once the mutant is in the tree: exit 1, the command never run
BUSY_ON_MUTANT = "#!/bin/sh\nif grep -q 'a - b' calc.py; then exit 1; fi\nexec \"$@\"\n"


def test_a_wrapper_that_refuses_a_patch_run_makes_it_inconclusive_never_killed(
    repo: Path,
    host: Path,
    tmp_path: Path,
) -> None:
    wrap(host, tmp_path / "busy", BUSY_ON_MUTANT)
    runs = tmp_path / "runs"
    killed = patch(repo, "add.patch", "a + b", "a - b")
    result = mutate(repo, killed, test=f"echo ran >> {runs} && {TESTS}")
    assert result.returncode == 3, result.stdout + result.stderr
    assert f"{killed}: exit 1 inconclusive: test command did not start" in "\n".join(log(repo))
    assert runs.read_text().splitlines() == ["ran"]  # the head run only
    assert clean(repo) and (repo / "calc.py").read_text() == MODULE


def test_a_wrapper_that_refuses_the_head_run_is_refused_not_read_as_a_failing_head(
    repo: Path,
    host: Path,
    tmp_path: Path,
) -> None:
    wrap(host, tmp_path / "busy", "#!/bin/sh\nexit 1\n")
    killed = patch(repo, "add.patch", "a + b", "a - b")
    result = mutate(repo, killed)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "before" in result.stderr and "heavy wrapper refused it" in result.stderr
    assert clean(repo)


def test_a_wrapper_gone_after_the_head_run_is_refused_with_the_tree_restored(
    repo: Path,
    host: Path,
    tmp_path: Path,
) -> None:
    script = wrap(host, tmp_path / "wrap", '#!/bin/sh\nexec "$@"\n')
    killed = patch(repo, "add.patch", "a + b", "a - b")
    # the head run passes and takes the wrapper away, so the patch's run can't launch it
    result = mutate(repo, killed, test=f"{TESTS} && rm -f {script}")
    assert result.returncode == 2, result.stdout + result.stderr
    assert "can't be started" in result.stderr
    assert clean(repo) and (repo / "calc.py").read_text() == MODULE


def test_a_wrapper_exec_refuses_with_no_head_run_is_refused_with_the_tree_restored(
    repo: Path,
    host: Path,
    tmp_path: Path,
) -> None:
    policy(
        repo, 0
    )  # no head run: the first launch of the wrapper is the patch's, after it is applied
    wrap(host, tmp_path / "noexec", "echo no interpreter line\n")
    killed = patch(repo, "add.patch", "a + b", "a - b")
    result = mutate(repo, killed)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "can't be started" in result.stderr
    assert clean(repo) and (repo / "calc.py").read_text() == MODULE


def test_the_marker_leaves_the_test_commands_exit_and_output_as_they_were(
    repo: Path,
    host: Path,
    tmp_path: Path,
) -> None:
    wrap(host, tmp_path / "wrap", '#!/bin/sh\nexec "$@"\n')
    killed = patch(repo, "add.patch", "a + b", "a - b")
    result = mutate(repo, killed, test=f"{sys.executable} test_calc.py")
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{killed}: exit 1 killed" in log(repo)


# a git that runs the real one, then, for a patch's `git apply <patch>` (no --check, no -R), stops mutate.py (its parent)
# with STOP before it returns: the stop lands while the tree already holds the patch
STOPS_AFTER_APPLY = """#!/bin/sh
{git} "$@"
code=$?
case " $* " in
  *" apply --check "*|*" apply -R "*) ;;
  *" apply "*) kill -{stop} $PPID ;;
esac
exit $code
"""


@pytest.mark.parametrize("stop", [signal.SIGTERM, signal.SIGINT])
def test_a_stop_right_after_git_apply_still_restores_the_tree(
    repo: Path, tmp_path: Path, stop: signal.Signals
) -> None:
    shim = tmp_path / "bin" / "git"
    shim.parent.mkdir()
    shim.write_text(STOPS_AFTER_APPLY.format(git=shutil.which("git"), stop=stop.name[3:]))
    shim.chmod(0o755)
    killed = patch(repo, "add.patch", "a + b", "a - b")
    result = mutate(repo, killed, env={"PATH": f"{shim.parent}{os.pathsep}{os.environ['PATH']}"})
    assert result.returncode == -stop, result.stdout + result.stderr
    assert f"stopped by {stop.name}" in log(repo)
    assert clean(repo) and (repo / "calc.py").read_text() == MODULE


# portable non-blocking lock wrapper (fcntl.flock, no flock(1) binary needed on macOS) that logs each admission
NONBLOCKING_LOCK = """#!{python}
import fcntl, os, subprocess, sys
fd = os.open({lock!r}, os.O_WRONLY | os.O_CREAT, 0o644)
try:
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit(1)
with open({admitted!r}, "a") as handle:
    handle.write("admitted\\n")
sys.exit(subprocess.run(sys.argv[1:]).returncode)
"""


def clean_env_lock_wrapper(host: Path, tmp_path: Path) -> tuple[Path, Path]:
    lock = tmp_path / "admit.lock"
    admitted = tmp_path / "admitted.log"
    locker = tmp_path / "locker"
    locker.write_text(
        NONBLOCKING_LOCK.format(python=sys.executable, lock=str(lock), admitted=str(admitted))
    )
    locker.chmod(0o755)
    wrapper = f"{shlex.quote(str(locker))} env -i PATH=/bin:/usr/bin"
    (host / ".agents" / "loop.local.yml").write_text(f"host:\n  heavy_wrapper: {wrapper!r}\n")
    return lock, admitted


@pytest.mark.parametrize("short_seconds", [120, 0])
def test_a_wrapper_that_clears_the_environment_still_kills_mutants(
    repo: Path,
    host: Path,
    tmp_path: Path,
    short_seconds: int,
) -> None:
    if short_seconds == 0:
        policy(repo, 0)
    _lock, admitted = clean_env_lock_wrapper(host, tmp_path)
    weird_tmp = tmp_path / "tmp 'with space'"
    weird_tmp.mkdir()
    killed = patch(repo, "add.patch", "a + b", "a - b")
    result = mutate(
        repo,
        killed,
        test=f"{shlex.quote(sys.executable)} test_calc.py",
        env={"TMPDIR": str(weird_tmp)},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{killed}: exit 1 killed" in log(repo)
    assert admitted.read_text().splitlines() == (
        ["admitted"] if short_seconds == 0 else ["admitted", "admitted"]
    )
    assert clean(repo) and (repo / "calc.py").read_text() == MODULE


@pytest.mark.parametrize(
    ("short_seconds", "expected_code"),
    [(120, 2), (0, 3)],
)
def test_a_clean_env_wrapper_with_a_held_lock_still_refuses_and_restores(
    repo: Path,
    host: Path,
    tmp_path: Path,
    short_seconds: int,
    expected_code: int,
) -> None:
    if short_seconds == 0:
        policy(repo, 0)
    lock, admitted = clean_env_lock_wrapper(host, tmp_path)
    killed = patch(repo, "add.patch", "a + b", "a - b")
    with lock.open("w") as held:
        fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = mutate(repo, killed, test=f"{shlex.quote(sys.executable)} test_calc.py")
    assert result.returncode == expected_code, result.stdout + result.stderr
    if expected_code == 2:
        assert "heavy wrapper refused it" in result.stderr
    else:
        assert f"{killed}: exit 1 inconclusive: test command did not start" in "\n".join(log(repo))
    assert not admitted.exists()
    assert clean(repo) and (repo / "calc.py").read_text() == MODULE


@pytest.mark.parametrize("wrapper_setting", [None, "none", "env --"])
@pytest.mark.parametrize("short_seconds", [120, 0])
def test_a_host_forbidden_test_command_is_refused_before_running_and_restores_the_tree(
    repo: Path,
    host: Path,
    tmp_path: Path,
    wrapper_setting: str | None,
    short_seconds: int,
) -> None:
    if short_seconds == 0:
        policy(repo, 0)
    if wrapper_setting is not None:
        (host / ".agents" / "loop.local.yml").write_text(
            f"host:\n  heavy_wrapper: {wrapper_setting!r}\n"
        )
    forbids = tmp_path / "host-commands"
    forbids.write_text("echo example\n")
    ran = repo / "ran"
    killed = patch(repo, "add.patch", "a + b", "a - b")
    result = mutate(
        repo,
        killed,
        test="echo example > ran",
        env={"AGENT_HOST_COMMANDS": str(forbids)},
    )
    assert result.returncode == 2, result.stdout + result.stderr
    assert "echo example" in result.stderr
    assert not ran.exists()
    assert clean(repo) and (repo / "calc.py").read_text() == MODULE


@pytest.mark.parametrize("gate_slots", ["1", "off"])
@pytest.mark.parametrize("short_seconds", [120, 0])
def test_a_malformed_heavy_wrapper_is_refused_in_every_lane_never_a_survivor(
    repo: Path,
    host: Path,
    gate_slots: str,
    short_seconds: int,
) -> None:
    if short_seconds == 0:
        policy(repo, 0)
    (host / ".agents" / "loop.local.yml").write_text(
        'host:\n  heavy_wrapper: "wrap \'unterminated"\n'
    )
    killed = patch(repo, "add.patch", "a + b", "a - b")
    result = mutate(repo, killed, env={"GATE_SLOTS": gate_slots})
    assert result.returncode == 2, result.stdout + result.stderr
    assert "loop.local.yml" in result.stderr and "host.heavy_wrapper" in result.stderr
    assert "Traceback" not in result.stderr
    assert clean(repo) and (repo / "calc.py").read_text() == MODULE


@pytest.mark.parametrize("wrapper_setting", ["none", "env --", None])
def test_short_lane_clears_slot_held_when_wrapper_takes_the_slot_and_keeps_it_when_unset(
    repo: Path,
    host: Path,
    tmp_path: Path,
    wrapper_setting: str | None,
) -> None:
    if wrapper_setting is not None:
        (host / ".agents" / "loop.local.yml").write_text(
            f"host:\n  heavy_wrapper: {wrapper_setting!r}\n"
        )
    seen = tmp_path / "held.log"
    killed = patch(repo, "add.patch", "a + b", "a - b")
    result = mutate(
        repo,
        killed,
        test=f'printf "%s\\n" "$LOOP_GATE_SLOT_HELD" >> {shlex.quote(str(seen))} && {TESTS}',
        env={"XDG_CACHE_HOME": str(tmp_path / "cache"), "GATE_SLOTS": "1"},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    lines = seen.read_text().splitlines()
    assert len(lines) == 2  # head + mutant
    if wrapper_setting is None:
        assert all(line.endswith("/gatekeeper/gate.short.lock") for line in lines), lines
    else:
        assert lines == ["", ""], lines
        assert not (tmp_path / "cache" / "gatekeeper").exists()
