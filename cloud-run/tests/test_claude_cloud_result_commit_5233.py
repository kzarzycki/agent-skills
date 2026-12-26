"""The commits ``claude_cloud.py run`` and ``setup`` ask a session for: a subject a Conventional Commits ``commit-msg``
hook accepts, and the exit codes read back from the body (#5233)."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from test_claude_cloud import World, cc, git, make_repo, no_wait, run_setup, world

__all__ = ["world"]  # the fixture

needs_script = pytest.mark.skipif(
    shutil.which("script") is None, reason="needs util-linux or BSD script"
)

# the subject rule of the Conventional Commits hooks, and the blank line before the body
HOOK = """#!/bin/sh
sed -n 1p "$1" | grep -qE '^(build|chore|ci|docs|feat|fix|perf|refactor|revert|style|test)(\\([^)]+\\))?!?: .+' || {
  echo "[Bad commit message] >> $(sed -n 1p "$1")"; exit 1; }
[ -z "$(sed -n 2p "$1")" ]
"""


def asked(task: str) -> str:
    """The message template the task shows the session."""
    found = re.search(r"```text\n(.*?)\n```", task, re.DOTALL)
    assert found, "the task shows no commit message"
    return found[1]


def commit(root: Path, message: str) -> subprocess.CompletedProcess:
    """``git commit`` through the repository's own Conventional Commits hook."""
    hook = root / ".git/hooks/commit-msg"
    hook.write_text(HOOK)
    hook.chmod(0o755)
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    return subprocess.run(
        ["git", *who, "commit", "-q", "--allow-empty", "-F", "-"],
        cwd=root,
        check=False,
        input=message,
        text=True,
        capture_output=True,
    )


def feature(tmp_path: Path) -> Path:
    root = make_repo(tmp_path)
    git("checkout", "-q", "-b", "feature", cwd=root)
    git("push", "-q", "origin", "feature", cwd=root)
    (root / ".claude/settings.local.json").write_text(
        '{"remote": {"defaultEnvironmentId": "env_x"}}'
    )
    return root


def test_the_hook_refuses_the_old_result_commit_5233(tmp_path: Path) -> None:
    refused = commit(make_repo(tmp_path), "exit 0\n\nok")
    assert refused.returncode and "[Bad commit message] >> exit 0" in refused.stderr


@needs_script
@pytest.mark.parametrize("code", [0, 3])
def test_result_commit_is_conventional_and_gives_the_exit_code_back_5233(
    tmp_path: Path,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    code: int,
) -> None:
    root = feature(tmp_path)
    template = asked(cc.run_task("make test", "feature", "HEAD", "claude-cloud-run/ana/x"))
    # the output holds an exit line of its own, which must not replace the command's
    message = template.replace("<code>", str(code)).replace("<output>", "  boom\nexit 7\nlast")
    assert (made := commit(root, message)).returncode == 0, made.stderr
    monkeypatch.setenv("FAKE_PROOF", git("log", "-1", "--format=%B", cwd=root))
    git("reset", "-q", "--hard", "origin/feature", cwd=root)
    assert cc.run_command("make test", path=str(root), **no_wait()) == code
    out, err = capfd.readouterr()
    assert "\n  boom\nexit 7\nlast\n" in out and cc.RUN_SUBJECT not in out
    assert f"claude-cloud run: exit {code}" in err


@needs_script
def test_result_commit_without_an_exit_line_fails_the_route_5233(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    root = feature(tmp_path)
    monkeypatch.setenv("FAKE_PROOF", f"{cc.RUN_SUBJECT}\n\nthe command said exit 0")
    assert cc.run_command("make test", path=str(root), **no_wait()) == 125
    assert "names no `exit <n>` line" in capfd.readouterr().err


@needs_script
@pytest.mark.parametrize(("codes", "result"), [((0, 0), 0), ((2, 0), 1), ((0, 2), 1)])
def test_proof_commit_is_conventional_and_gives_each_exit_code_back_5233(
    tmp_path: Path,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    codes: tuple[int, int],
    result: int,
) -> None:
    root = make_repo(tmp_path)
    subject, line = asked(cc.proof_task(["make a", "make b"], "ana")).split("\n\n")
    lines = [
        line.replace("<command>", c).replace("<code>", str(n))
        for c, n in zip(("make a", "make b"), codes, strict=True)
    ]
    assert (made := commit(root, "\n".join([subject, "", *lines]))).returncode == 0, made.stderr
    monkeypatch.setenv("FAKE_PROOF", git("log", "-1", "--format=%B", cwd=root))
    git("reset", "-q", "--hard", "HEAD~1", cwd=root)
    assert run_setup(root) == result
    proof = [x for x in capfd.readouterr().out.splitlines() if x.startswith("proof:")]
    assert proof == [f"proof: {x}" for x in lines]


@needs_script
def test_proof_commit_that_names_no_exit_code_fails_setup_5233(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path)
    monkeypatch.setenv("FAKE_PROOF", cc.PROOF_SUBJECT)
    assert run_setup(root) == 1
    assert "names no `<command>: exit <n>` line" in capfd.readouterr().err


def test_a_refused_result_commit_is_reported_never_worked_around_5233(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for task in (cc.run_task("true", "main", "HEAD", "r"), cc.proof_task(["true"], "ana")):
        assert "--no-verify" not in task and "SKIP=" not in task
        assert "If the commit or the push is refused, do not work around the refusal" in task
    monkeypatch.setattr(cc, "start_session", lambda *a, **kw: 0)
    ticks = iter(range(0, 10_000, 200))
    with pytest.raises(cc.Refused, match="its result commit or push was refused"):
        cc.handoff(
            "task",
            "r",
            tmp_path,
            "main",
            lambda *cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", ""),
            lambda line="", err=False: None,
            900,
            sleep=lambda _s: None,
            clock=lambda: next(ticks),
        )
