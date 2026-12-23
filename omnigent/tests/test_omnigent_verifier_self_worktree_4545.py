"""omnigent_agent.py: a verifier starts in a remote main checkout and makes its own worktree (#4545)."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from test_omnigent_agent import FakeOmnigent, omnigent_agent

HEAD = "a" * 40
BRIEF = f"Review it.\n- Reviewed head: {HEAD}\n- Budget: 40 tool calls\n"


class NoRead(FakeOmnigent):
    """A server whose host can't be read: a remote start that tried would fail here, so none may."""

    def read_file(self, *a: object, **k: object) -> str:  # type: ignore[override]
        raise AssertionError("a remote self-worktree start reads no head from the host")


def test_a_remote_verifier_start_skips_the_head_check_without_reading_the_host() -> None:
    omnigent_agent.refuse_stale_workspace(
        NoRead(), BRIEF, Path("/remote/main"), True, "h", None, True
    )  # no raise, no ssh, no read


def test_a_remote_start_without_self_worktree_runs_the_remote_head_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []

    def head(_og: object, _sid: str, ws: str) -> str:
        seen.append(ws)
        return "b" * 40

    monkeypatch.setattr(omnigent_agent, "live_sessions", lambda *_a: [{"id": "s1"}])
    monkeypatch.setattr(omnigent_agent, "workspace_head", head)
    with pytest.raises(omnigent_agent.Fail, match="not the brief's Reviewed head"):
        omnigent_agent.refuse_stale_workspace(
            FakeOmnigent(), BRIEF, Path("/remote/main"), True, "h"
        )
    assert seen == ["/remote/main"]


def test_a_local_start_without_self_worktree_keeps_the_strict_check(tmp_path: Path) -> None:
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "c"], check=True)
    with pytest.raises(omnigent_agent.Fail, match="not the brief's Reviewed head"):
        omnigent_agent.refuse_stale_workspace(FakeOmnigent(), BRIEF, tmp_path, False, "h")
    omnigent_agent.refuse_stale_workspace(FakeOmnigent(), BRIEF, tmp_path, False, "h", None, True)


def test_the_note_names_the_head_tells_a_detached_worktree_and_is_added_once() -> None:
    out = omnigent_agent.self_worktree_brief(BRIEF, Path("/remote/main"))
    assert out.endswith(BRIEF) and HEAD in out.split("Review it.")[0]
    assert "worktree add --detach" in out and "worktree remove" in out
    assert omnigent_agent.self_worktree_brief(out, Path("/remote/main")) == out
    assert omnigent_agent.self_worktree_brief("no head\n", Path("/w")) == "no head\n"


def test_a_local_self_worktree_start_goes_ahead_and_sends_the_note(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "c"], check=True)
    og = FakeOmnigent()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text(BRIEF)
    argv = [
        "start",
        "codex",
        "t",
        "b.md",
        str(tmp_path / "r.md"),
        "--role",
        role_file("verifier.md"),
    ]
    assert omnigent_agent.main(argv) == 1  # strict without the flag
    assert og.sessions == {}
    assert omnigent_agent.main([*argv, "--self-worktree"]) == 0
    assert "Self-worktree (zero-SSH start)" in (tmp_path / "r.md.brief").read_text()
