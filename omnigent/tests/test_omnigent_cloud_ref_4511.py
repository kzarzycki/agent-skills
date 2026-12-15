"""omnigent_agent.py: a claude-cloud start sends its branch's upstream as the cloud ref whenever one is set, and
refuses an unpushed branch with no upstream before any session exists (#4511)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401  (the fixtures apply here by name)

omnigent_agent = base.omnigent_agent
READS_CLOUD_REF_REMOTE = True  # conftest's no_origin_reads leaves the real ls-remote in place


def git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def checkout(tmp_path: Path) -> Path:
    """A checkout on `main` whose origin is a local bare repo holding `main`, with a cloud env pinned."""
    origin = tmp_path / "origin.git"
    git("init", "-q", "--bare", "-b", "main", str(origin), cwd=tmp_path)
    root = tmp_path / "co"
    root.mkdir()
    git("init", "-q", "-b", "main", cwd=root)
    git("remote", "add", "origin", str(origin), cwd=root)
    git("commit", "-q", "--allow-empty", "-m", "one", cwd=root)
    git("push", "-q", "origin", "main", cwd=root)
    (root / ".agents").mkdir()
    (root / ".agents/loop.local.yml").write_text("cloud:\n  env: env_pin\n")
    return root


def test_a_branch_tracking_a_differently_named_remote_branch_sends_the_remote_name(
    tmp_path: Path,
) -> None:
    root = checkout(tmp_path)
    git("checkout", "-q", "-b", "fix/4509-thing", cwd=root)
    git("push", "-q", "-u", "origin", "fix/4509-thing:claude/ready-4509", cwd=root)
    assert omnigent_agent.cloud_target(root)["cloud_ref"] == "claude/ready-4509"


def test_an_unpushed_branch_with_no_upstream_is_refused_naming_the_push(tmp_path: Path) -> None:
    root = checkout(tmp_path)
    git("checkout", "-q", "-b", "fix/local-only", cwd=root)
    with pytest.raises(
        omnigent_agent.Fail,
        match=r"no upstream, and origin has no branch fix/local-only.*`git push -u origin fix/local-only`",
    ):
        omnigent_agent.cloud_target(root)
    # nothing was pushed for the caller
    assert git("ls-remote", "--heads", "origin", cwd=root).count("fix/local-only") == 0
    # a --cloud-ref flag names the ref instead, with no remote check
    assert omnigent_agent.cloud_target(root, cloud_ref="main")["cloud_ref"] == "main"


def test_a_pushed_branch_with_no_upstream_sends_its_own_name(tmp_path: Path) -> None:
    root = checkout(tmp_path)
    git("checkout", "-q", "-b", "feature", cwd=root)
    git("push", "-q", "origin", "feature", cwd=root)  # no -u: no upstream is set
    assert omnigent_agent.cloud_target(root)["cloud_ref"] == "feature"


def test_a_launch_branch_still_sends_its_upstream_and_none_without_one(tmp_path: Path) -> None:
    root = checkout(tmp_path)
    git("checkout", "-q", "-b", "launch/ld1", cwd=root)
    assert "cloud_ref" not in omnigent_agent.cloud_target(root)
    git("config", "branch.launch/ld1.remote", "origin", cwd=root)
    git("config", "branch.launch/ld1.merge", "refs/heads/main", cwd=root)
    assert omnigent_agent.cloud_target(root)["cloud_ref"] == "main"


def test_an_unpushed_branch_is_refused_before_any_session_is_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.Posting()
    og.harnesses = {"claude-cloud": omnigent_agent.CLOUD_HARNESS}
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: og)
    monkeypatch.setattr(omnigent_agent, "host_capacity", lambda *_a, **_k: (True, "ok"))
    root = checkout(tmp_path)
    git("checkout", "-q", "-b", "fix/local-only", cwd=root)
    (root / "tmp" / "loop").mkdir(parents=True)
    (root / "brief.md").write_text("do the task\n")
    monkeypatch.chdir(root)
    argv = ["start", "claude-cloud", "t", "brief.md", "tmp/loop/report.md", "--top-level"]
    assert omnigent_agent.main(argv) != 0
    assert og.bodies == []
