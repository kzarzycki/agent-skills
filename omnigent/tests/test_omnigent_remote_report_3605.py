"""omnigent_agent.py: refuse a placed remote cloud start whose report path lies inside the remote --workspace or cannot be created locally (#3605)."""

from __future__ import annotations

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    no_sleep,
    omnigent_agent,
    this_repo,
    trusted_folders,
)
from test_omnigent_agent_cloud_host import CLOUD, cloud_far, row


def test_placed_cloud_start_refuses_report_inside_nonexistent_remote_workspace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        omnigent_agent, "pr_head", lambda *a: "c" * 40
    )  # a remote --pr start reads the tip (#4623)
    monkeypatch.setattr(omnigent_agent, "pr_branch", lambda *a: "claude/x")
    og = cloud_far(monkeypatch, tmp_path, [row("h", 100, CLOUD), row("far", 9000, CLOUD)])
    remote_ws = "/nonexistent-remote-host/dev/project-cloud"
    og.procs["far"][f"{remote_ws}/.claude/settings.local.json"] = base.PINNED

    rc = omnigent_agent.main(
        [
            "start",
            "claude-cloud",
            "worker",
            "do X",
            f"{remote_ws}/tmp/loop/x.report.md",
            "--pr",
            "owner/repo#42",
            "--host",
            "far",
            "--workspace",
            remote_ws,
            "--confirm-seconds",
            "0",
        ]
    )
    err = capsys.readouterr().err
    assert rc == 1
    assert og.sessions == {}
    assert "inside the remote --workspace" in err
    assert "written on this host" in err


def test_placed_cloud_start_accepts_local_report_path_with_remote_workspace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        omnigent_agent, "pr_head", lambda *a: "c" * 40
    )  # a remote --pr start reads the tip (#4623)
    monkeypatch.setattr(omnigent_agent, "pr_branch", lambda *a: "claude/x")
    og = cloud_far(monkeypatch, tmp_path, [row("h", 100, CLOUD), row("far", 9000, CLOUD)])
    remote_ws = "/nonexistent-remote-host/dev/project-cloud"
    og.procs["far"][f"{remote_ws}/.claude/settings.local.json"] = base.PINNED
    local_report = tmp_path / "tmp" / "loop" / "x.report.md"

    rc = omnigent_agent.main(
        [
            "start",
            "claude-cloud",
            "worker",
            "do X",
            str(local_report),
            "--pr",
            "owner/repo#42",
            "--host",
            "far",
            "--workspace",
            remote_ws,
            "--confirm-seconds",
            "0",
        ]
    )
    assert rc == 0
    assert local_report.parent.is_dir()
    assert og.hosts_of == {"s0": "far"}


def test_placed_cloud_start_turns_report_mkdir_oserror_into_clean_fail(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    og = cloud_far(monkeypatch, tmp_path, [row("h", 100, CLOUD), row("far", 9000, CLOUD)])
    remote_ws = "/nonexistent-remote-host/dev/project-cloud"
    og.procs["far"][f"{remote_ws}/.claude/settings.local.json"] = base.PINNED
    bad_report = tmp_path / "unwritable" / "x.report.md"
    orig_mkdir = Path.mkdir

    def deny_report_dir(self: Path, *args: object, **kwargs: object) -> None:
        if self == bad_report.parent:
            raise OSError(30, "Read-only file system", str(self))
        orig_mkdir(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "mkdir", deny_report_dir)
    rc = omnigent_agent.main(
        [
            "start",
            "claude-cloud",
            "worker",
            "do X",
            str(bad_report),
            "--host",
            "far",
            "--workspace",
            remote_ws,
            "--confirm-seconds",
            "0",
        ]
    )
    err = capsys.readouterr().err
    assert rc == 1
    assert og.sessions == {}
    assert "cannot create report directory" in err


def test_placed_cloud_start_relative_workspace_message_says_report_is_local(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    og = cloud_far(monkeypatch, tmp_path, [row("h", 100, CLOUD), row("far", 9000, CLOUD)])
    rc = omnigent_agent.main(
        [
            "start",
            "claude-cloud",
            "worker",
            "do X",
            str(tmp_path / "r.md"),
            "--host",
            "far",
            "--workspace",
            "relative/dir",
            "--confirm-seconds",
            "0",
        ]
    )
    err = capsys.readouterr().err
    assert rc == 1
    assert og.sessions == {}
    assert "report is written on this host" in err


def test_remote_top_level_lead_still_allows_report_inside_remote_workspace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    og = cloud_far(monkeypatch, tmp_path, [row("h", 100, CLOUD), row("far", 9000, CLOUD)])
    remote_ws = "/nonexistent-remote-host/dev/project-cloud"
    og.procs["far"][f"{remote_ws}/.claude/settings.local.json"] = base.PINNED
    rc = omnigent_agent.main(
        [
            "start",
            "claude-cloud",
            "lead",
            "do X",
            f"{remote_ws}/tmp/loop/lead.report.md",
            "--top-level",
            "--host",
            "far",
            "--workspace",
            remote_ws,
            "--confirm-seconds",
            "0",
        ]
    )
    assert rc == 0
    assert og.hosts_of == {"s0": "far"}
    assert not Path(remote_ws).exists()


def test_placed_cloud_start_allows_report_when_remote_workspace_also_exists_locally(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Two hosts sharing the same path layout: when the remote --workspace also exists locally,
    putting report inside it succeeds (`rc == 0`) rather than tripping the non-local refusal (#3653)."""
    monkeypatch.setattr(
        omnigent_agent, "pr_head", lambda *a: "c" * 40
    )  # a remote --pr start reads the tip (#4623)
    monkeypatch.setattr(omnigent_agent, "pr_branch", lambda *a: "claude/x")
    og = cloud_far(monkeypatch, tmp_path, [row("h", 100, CLOUD), row("far", 9000, CLOUD)])
    shared_ws = tmp_path / "shared-cloud"
    shared_ws.mkdir()
    og.procs["far"][f"{shared_ws}/.claude/settings.local.json"] = base.PINNED
    report = shared_ws / "tmp" / "loop" / "x.report.md"

    rc = omnigent_agent.main(
        [
            "start",
            "claude-cloud",
            "worker",
            "do X",
            str(report),
            "--pr",
            "owner/repo#42",
            "--host",
            "far",
            "--workspace",
            str(shared_ws),
            "--confirm-seconds",
            "0",
        ]
    )
    assert rc == 0
    assert og.hosts_of == {"s0": "far"}
    assert report.parent.is_dir()


def test_start_turns_held_mkdir_oserror_into_clean_fail(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`start()` directly converts an OSError from `held_of(report).parent.mkdir` into a clean Fail (#3653)."""
    og = base.FakeOmnigent()
    bad_report = tmp_path / "unwritable" / "x.report.md"
    orig_mkdir = Path.mkdir

    def deny_held_dir(self: Path, *args: object, **kwargs: object) -> None:
        if self == bad_report.parent:
            raise OSError(30, "Read-only file system", str(self))
        orig_mkdir(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "mkdir", deny_held_dir)
    with pytest.raises(omnigent_agent.Fail, match="cannot create report directory"):
        omnigent_agent.start(og, "claude-cloud", "t", "do X", bad_report, None, 0)
