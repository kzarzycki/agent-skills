"""omnigent_agent.py: refuse a placed remote cloud start whose report path lies inside the remote --workspace or cannot be created locally (#3605)."""

from __future__ import annotations

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import (  # noqa: F401
    no_model,
    no_sleep,
    omnigent_agent,
    this_repo,
    trusted_folders,
)
from test_omnigent_agent_cloud_host import CLOUD, cloud_far, row


def test_placed_cloud_start_refuses_report_inside_nonexistent_remote_workspace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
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
