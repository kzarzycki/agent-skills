"""``claude_cloud.py run``: a long default wait that names its result branch, and a result commit no ``commit-msg``
hook can reject (#5234)."""

import re
import subprocess
from pathlib import Path

import pytest
from test_claude_cloud import cc, git, make_repo


def test_run_waits_three_hours_by_default_5234(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[float] = []
    monkeypatch.setattr(cc, "run_command", lambda command, wait, path: seen.append(wait) or 0)
    assert cc.main(["run", "--", "true"]) == 0
    assert cc.main(["run", "--timeout", "7", "--", "true"]) == 0
    assert seen == [10800, 7]


def test_the_wait_names_its_branch_at_start_and_on_timeout_5234(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines: list[str] = []
    monkeypatch.setattr(cc, "start_session", lambda *a, **kw: lines.append("started") or 0)
    ticks = iter(range(0, 10_000, 200))
    with pytest.raises(cc.Refused) as refused:
        cc.handoff(
            "task",
            "claude-cloud-run/ana/x",
            tmp_path,
            "main",
            lambda *cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", ""),
            lambda line="", err=False: lines.append(line),
            900,
            sleep=lambda _s: None,
            clock=lambda: next(ticks),
        )
    assert lines[:2] == ["result branch claude-cloud-run/ana/x", "started"]
    assert "git fetch origin claude-cloud-run/ana/x" in str(refused.value)
    assert any(line.startswith("still waiting for claude-cloud-run/ana/x") for line in lines)


@pytest.mark.parametrize(
    "task",
    [
        lambda head: cc.run_task("true", "main", head, "claude-cloud-run/ana/x"),
        lambda _head: cc.proof_task(["true"], "ana").replace(
            "claude-cloud-proof/ana", "claude-cloud-run/ana/x"
        ),
    ],
    ids=["run", "setup"],
)
def test_the_result_commit_passes_a_commit_msg_hook_and_still_meets_pre_push_5234(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, task
) -> None:
    root = make_repo(tmp_path)
    for who in ("AUTHOR", "COMMITTER"):  # the session's own identity
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@example.com")
    for name, body in (("commit-msg", "exit 1"), ("pre-push", f"touch '{tmp_path}/pre-push-ran'")):
        hook = root / ".git/hooks" / name
        hook.write_text(f"#!/bin/sh\n{body}\n")
        hook.chmod(0o755)
    found = re.search(r"`(c=\$\(git commit-tree [^`]+)`", task(git("rev-parse", "HEAD", cwd=root)))
    assert found, "the task names no commit-tree command"
    message = tmp_path / "message"
    message.write_text("exit 3\n\nboom\n")
    subprocess.run(["sh", "-c", found[1].replace("<file>", str(message))], cwd=root, check=True)
    bare = tmp_path / "origin/widget.git"
    assert git("log", "-1", "--format=%s", "claude-cloud-run/ana/x", cwd=bare) == "exit 3"
    assert (tmp_path / "pre-push-ran").exists()
