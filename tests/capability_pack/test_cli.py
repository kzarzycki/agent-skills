from __future__ import annotations

import os
from pathlib import Path

import pytest

from tools.capability_pack import cli, qualify
from tools.capability_pack.model import QualificationResult
from tools.capability_pack.qualify import (
    BreakingDriftError,
    PortRequiredError,
    QualificationError,
)


@pytest.mark.parametrize(
    ("command", "mode"),
    [("update", "update"), ("check", "locked")],
)
def test_cli_maps_commands_to_qualification_modes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    mode: str,
) -> None:
    """Catch update resolving a lock or check mutating through refresh mode."""
    package = tmp_path / "engineering"
    package.mkdir()
    seen = []

    def fake_qualify(root: Path, selected_mode: str, summary_path: Path | None = None):
        seen.append((root, selected_mode, summary_path))
        return QualificationResult(False, "1" * 40, (), (), "current")

    monkeypatch.setattr(cli, "qualify", fake_qualify)

    assert cli.main([command, str(package), "--summary", str(tmp_path / "summary.txt")]) == 0
    assert seen == [(package, mode, tmp_path / "summary.txt")]


@pytest.mark.parametrize(
    ("error", "exit_code"),
    [
        (BreakingDriftError("removed alpha"), 3),
        (QualificationError("patch failed"), 4),
    ],
)
def test_cli_maps_qualification_failures_to_stable_exit_codes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    exit_code: int,
) -> None:
    """Catch automation treating breaking drift or reproduction failure as usage errors."""
    package = tmp_path / "engineering"
    package.mkdir()

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(cli, "qualify", fail)

    assert cli.main(["check", str(package)]) == exit_code


def test_cli_port_required_exits_five_and_saves_deltas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Catch a pending port reading as an ordinary reproduction failure."""
    package = tmp_path / "engineering"
    package.mkdir()
    error = PortRequiredError("upstream", "1" * 40, "2" * 40, (("alpha", "skills/alpha"),))

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(cli, "qualify", fail)
    monkeypatch.setattr(cli, "upstream_deltas", lambda _: {"alpha": "+rule\n"})

    assert cli.main(["update", str(package)]) == 5
    delta = tmp_path / "artifacts" / "engineering-deltas" / "deltas" / "alpha.diff"
    assert delta.read_text() == "+rule\n"


def test_cli_returns_usage_exit_for_bad_syntax() -> None:
    """Catch argparse terminating the host process instead of returning the contract code."""
    assert cli.main(["unknown", "engineering"]) == 2


def test_cli_returns_configuration_exit_for_missing_package(tmp_path: Path) -> None:
    """Catch a bad package path being reported as a reproduction failure."""
    assert cli.main(["check", str(tmp_path / "missing")]) == 2


@pytest.mark.parametrize(
    "malformed",
    [
        "[]\n",
        "directories:\n  - contents: invalid\n",
        "directories:\n  - contents:\n      - legalPaths: invalid\n",
    ],
)
def test_cli_maps_malformed_vendir_and_license_structures_to_configuration_exit(
    package: Path, fake_vendir: Path, malformed: str
) -> None:
    """Catch malformed YAML structures leaking AttributeError or returning exit 4."""
    (package / "vendir.yml").write_text(malformed)

    assert cli.main(["check", str(package)]) == 2


def test_cli_a_step_past_qualify_timeout_exits_78_with_the_timeout_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Catch a host too loaded to finish a step reading as a red change: land reruns exit 78, then stops."""
    package = tmp_path / "engineering"
    package.mkdir()
    (package / "vendir.yml").write_text(
        "apiVersion: vendir.k14s.io/v1alpha1\nkind: Config\ndirectories: []\n"
    )
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "vendir").write_text("#!/bin/sh\nsleep 5\n")
    (tools / "vendir").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("QUALIFY_TIMEOUT", "1")
    monkeypatch.setattr(
        cli, "qualify", lambda root, mode, summary=None: qualify._sync_manifest(root, mode)
    )

    assert cli.main(["check", str(package)]) == 78
    assert (
        "vendir sync timed out after 1 seconds; on a loaded host raise QUALIFY_TIMEOUT"
        in capsys.readouterr().err
    )


def test_cli_a_qualification_failure_that_is_no_timeout_still_exits_4(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Catch the timeout mapping swallowing a real failure: a failing test is red, never a machine fault."""
    package = tmp_path / "engineering"
    package.mkdir()

    def fail(*args, **kwargs):
        raise QualificationError("non-live package tests failed")

    monkeypatch.setattr(cli, "qualify", fail)

    assert cli.main(["check", str(package)]) == 4


def test_reconcile_pr_defaults_to_ready_and_passes_the_supersede_prefix(
    tmp_path, monkeypatch
) -> None:
    seen = {}
    monkeypatch.setattr(cli, "reconcile_pr", lambda repository, **options: seen.update(options))
    body = tmp_path / "body.md"
    body.write_text("body")
    argv = [
        "reconcile-pr",
        str(tmp_path),
        "--branch",
        "b",
        "--title",
        "t",
        "--body-file",
        str(body),
    ]
    assert (
        cli.main([*argv, "--commit-message", "m", "--supersede-prefix", "p-", "--base", "trunk"])
        == 0
    )
    assert seen["ready"] is True
    assert (seen["base"], seen["supersede_prefix"], seen["body"]) == ("trunk", "p-", "body")
    assert cli.main([*argv, "--commit-message", "m", "--draft"]) == 0
    assert seen["ready"] is False


def test_the_deprecated_draft_command_still_drafts_and_says_so(
    tmp_path, monkeypatch, capsys
) -> None:
    seen = {}
    monkeypatch.setattr(
        cli, "reconcile_draft_pr", lambda repository, **options: seen.update(options)
    )
    body = tmp_path / "body.md"
    body.write_text("body")
    argv = ["reconcile-draft-pr", str(tmp_path), "--branch", "b", "--title", "t"]
    assert cli.main([*argv, "--body-file", str(body), "--commit-message", "m"]) == 0
    assert seen["branch"] == "b"
    assert "deprecated" in capsys.readouterr().err
