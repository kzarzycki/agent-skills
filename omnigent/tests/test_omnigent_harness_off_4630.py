"""#4630: an account's `harnesses: {<name>: off}` refuses a start on that harness, naming the setting, and the
verifier fallback walks past it to the next entry."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_omnigent_agent import omnigent_agent
from test_verifier_harness_fallback import (  # noqa: F401  (og is a fixture)
    AGY_M,
    CLAUDE_M,
    CONFIG,
    T0,
    loop_yml,
    made,
    og,
    record,
    start,
)

LC = omnigent_agent.LOOP_CONFIG
OFF = "harnesses: {agy: off}\n"


def test_harness_off_start_refuses_naming_the_setting(og, role_file, capsys) -> None:  # noqa: F811
    loop_yml(CONFIG + OFF)
    assert omnigent_agent.main(["start", "agy", "t", "b.md", "r.md", "--harness", "agy"]) != 0
    assert "harnesses: {agy: off}" in capsys.readouterr().err
    assert made(og) == []


def test_harness_off_verifier_fallback_walks_past_it(og, role_file, monkeypatch) -> None:  # noqa: F811
    loop_yml(CONFIG + OFF)
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0)
    omnigent_agent.record_harness_unavailable("codex", "usage limit", reset=T0 + 3600, now=T0)
    assert start(og, role_file, "v1") == 0
    assert made(og) == [("claude", CLAUDE_M, None)]
    line = record("v1")
    assert f"agy/{AGY_M}=unavailable (harness agy is off:" in line
    assert line.endswith(f"claude/{CLAUDE_M}=selected")


def test_harness_off_verifier_asked_for_by_flag_refuses(og, role_file, capsys) -> None:  # noqa: F811
    loop_yml(CONFIG + OFF)
    assert start(og, role_file, "v1", "--harness", "agy") != 0
    assert "harnesses: {agy: off}" in capsys.readouterr().err
    assert made(og) == []


def test_harness_off_is_for_the_account_files_only(tmp_path: Path) -> None:
    home, repo = tmp_path / "home", tmp_path / "repo"
    (home / ".agents").mkdir(parents=True)
    (repo / ".agents").mkdir(parents=True)
    (home / ".agents" / "loop.yml").write_text(OFF)
    assert LC.harness_off(LC.load_config(repo, home=home), "agy") is not None
    assert LC.harness_off(LC.load_config(repo, home=home), "codex") is None
    (repo / ".agents" / "loop.yml").write_text(OFF)
    with pytest.raises(LC.ConfigError, match="never in a repo file"):
        LC.load_config(repo, home=home)
    (repo / ".agents" / "loop.yml").write_text("harnesses: {agy: on}\n")
    with pytest.raises(LC.ConfigError):
        LC.load_config(repo, home=home)
