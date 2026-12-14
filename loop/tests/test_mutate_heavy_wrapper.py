"""mutate.py under the host's heavy wrapper (#4239): a wrapper that refuses admission before the test command starts
(a busy `flock -n`) is never a kill, and a refusal while a patch is applied restores the tree before mutate exits."""

from __future__ import annotations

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
