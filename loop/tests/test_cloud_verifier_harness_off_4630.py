"""#4630: an account's `harnesses: {<name>: off}` refuses both cloud_verifier routes, `verify` and `thread`."""

# ruff: noqa: F811  (a fixture imported by name is redefined as a test parameter)

from __future__ import annotations

from pathlib import Path

import pytest
from test_cloud_verifier import checkout, cv  # noqa: F401 - `checkout` is a fixture
from test_cloud_verifier_agy_harness import command, vm  # noqa: F401 - `vm` is a fixture


@pytest.mark.parametrize("route", ["verify", "thread"])
def test_codex_off_refuses_the_route_before_any_pass(
    checkout,
    vm,
    tmp_path: Path,
    capsys,
    route: str,
) -> None:
    home, ran = vm
    (home / ".agents" / "loop.local.yml").write_text("harnesses: {codex: off}\n")
    brief = tmp_path / "b.md"
    brief.write_text("review\n")
    assert command([route, "--pr", "1", "--brief", str(brief)]) == 2
    assert "harnesses: {codex: off}" in capsys.readouterr().err
    assert ran == []


def test_agy_off_refuses_verify_on_agy(checkout, vm, tmp_path: Path, capsys) -> None:
    home, ran = vm
    (home / ".agents" / "loop.yml").write_text("harnesses: {agy: off}\n")
    brief = tmp_path / "b.md"
    brief.write_text("review\n")
    assert command(["verify", "--pr", "1", "--brief", str(brief), "--harness", "agy"]) == 2
    assert "harnesses: {agy: off}" in capsys.readouterr().err
    assert ran == []
