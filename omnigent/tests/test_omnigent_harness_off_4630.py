"""#4630: an account's `harnesses: {<name>: off}` refuses a start on that harness, naming the setting, and the
verifier fallback walks past it to the next entry."""

# ruff: noqa: F811  (a fixture imported by name is redefined as a test parameter)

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


def test_harness_off_start_refuses_naming_the_setting(og, role_file, capsys) -> None:
    loop_yml(CONFIG + OFF)
    assert omnigent_agent.main(["start", "agy", "t", "b.md", "r.md", "--harness", "agy"]) != 0
    assert "harnesses: {agy: off}" in capsys.readouterr().err
    assert made(og) == []


def test_harness_off_verifier_fallback_walks_past_it(og, role_file, monkeypatch) -> None:
    loop_yml(CONFIG + OFF)
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: T0)
    omnigent_agent.record_harness_unavailable("codex", "usage limit", reset=T0 + 3600, now=T0)
    assert start(og, role_file, "v1") == 0
    assert made(og) == [("claude", CLAUDE_M, None)]
    line = record("v1")
    assert f"agy/{AGY_M}=unavailable (harness agy is off:" in line
    assert line.endswith(f"claude/{CLAUDE_M}=selected")


def test_harness_off_verifier_asked_for_by_flag_refuses(og, role_file, capsys) -> None:
    loop_yml(CONFIG + OFF)
    assert start(og, role_file, "v1", "--harness", "agy") != 0
    assert "harnesses: {agy: off}" in capsys.readouterr().err
    assert made(og) == []


def _account(tmp_path: Path, setup: str = "", machine: str = "") -> tuple[Path, Path]:
    home, repo = tmp_path / "home", tmp_path / "repo"
    (home / ".agents").mkdir(parents=True)
    (repo / ".agents").mkdir(parents=True)
    if setup:
        (home / ".agents" / "loop.yml").write_text(setup)
    if machine:
        (home / ".agents" / "loop.local.yml").write_text(machine)
    return home, repo


def test_harness_off_reads_the_setup_and_the_machine_file_and_names_the_file(
    tmp_path: Path,
) -> None:
    home, _ = _account(tmp_path, setup=OFF, machine="harnesses: {codex: off}\n")
    assert str(home / ".agents" / "loop.yml") in LC.harness_off("agy", home)
    assert str(home / ".agents" / "loop.local.yml") in LC.harness_off("codex", home)
    assert LC.harness_off("claude", home) is None


def test_harness_off_is_refused_in_a_repo_file_and_only_off_is_a_value(tmp_path: Path) -> None:
    home, repo = _account(tmp_path, setup=OFF)
    (repo / ".agents" / "loop.yml").write_text(OFF)
    with pytest.raises(LC.ConfigError, match="never in a repo file"):
        LC.load_config(repo, home=home)
    (repo / ".agents" / "loop.yml").unlink()
    (home / ".agents" / "loop.yml").write_text("harnesses: {agy: on}\n")  # the account file itself
    with pytest.raises(LC.ConfigError, match="not one of off"):
        LC.harness_off("agy", home)
    (home / ".agents" / "loop.local.yml").write_text("harnesses: {agy: on}\n")
    (home / ".agents" / "loop.yml").write_text("")
    with pytest.raises(LC.ConfigError, match="not one of off"):
        LC.harness_off("agy", home)


def test_harness_off_survives_a_setup_file_that_replaces_the_account_s(
    og,
    role_file,
    tmp_path,
    capsys,
) -> None:
    loop_yml(CONFIG + OFF)
    other = tmp_path / "other.yml"
    other.write_text(CONFIG)  # a valid setup with agent defaults only
    assert (
        omnigent_agent.main(
            ["start", "agy", "t", "b.md", "r.md", "--harness", "agy", "--setup", str(other)]
        )
        != 0
    )
    assert "harnesses: {agy: off}" in capsys.readouterr().err
    assert made(og) == []


def test_harness_off_refuses_an_agent_registered_on_that_harness(og, role_file, capsys) -> None:
    loop_yml(CONFIG + OFF)
    og.harnesses["reviewer"] = "antigravity-native"
    assert omnigent_agent.main(["start", "reviewer", "t", "b.md", "r.md"]) != 0
    assert "harnesses: {agy: off}" in capsys.readouterr().err
    assert made(og) == []


@pytest.mark.parametrize("cmd", ["start", "run"])
@pytest.mark.parametrize(
    "name, registered, off",
    [
        ("reviewer", "acp:claude-cloud", "claude-cloud"),
        ("reviewer", "acp:agy-cloud", "agy"),
        ("codex-reviewer", "antigravity-native", "agy"),
        ("claude-reviewer", "codex-native", "codex"),
        ("reviewer", "claude-native", "claude"),
    ],
)
def test_harness_off_follows_the_registered_harness_not_the_name(
    og, role_file, capsys, cmd, name, registered, off
) -> None:
    loop_yml(CONFIG + f"harnesses: {{{off}: off}}\n")
    og.harnesses[name] = registered
    assert omnigent_agent.main([cmd, name, "t", "b.md", "r.md"]) != 0
    assert f"harnesses: {{{off}: off}}" in capsys.readouterr().err
    assert made(og) == []


@pytest.mark.parametrize("cmd", ["start", "run"])
@pytest.mark.parametrize(
    "name, registered",
    [
        ("reviewer", "antigravity-native"),
        ("claude-cloud", "antigravity-native"),
        ("agy", "codex-native"),
    ],
)
def test_harness_off_a_transient_registry_failure_never_skips_the_switch(
    og, role_file, capsys, monkeypatch, cmd, name, registered
) -> None:
    """The first lookup of a custom agent fails and the next resolves it: whichever name the agent has, the start
    stops, either at the failed lookup or where its session is created on the harness it resolved."""
    loop_yml(CONFIG + OFF)
    og.harnesses[name] = registered
    real, calls = og.harness, []

    def flaky(agent: str) -> str:
        calls.append(agent)
        if len(calls) == 1:
            raise omnigent_agent.Fail("registry timeout")
        return real(agent)

    monkeypatch.setattr(og, "harness", flaky)
    assert omnigent_agent.main([cmd, name, "t", "b.md", "r.md"]) != 0
    assert made(og) == []


@pytest.mark.parametrize("cmd", ["start", "run"])
def test_harness_off_names_the_setting_for_a_requested_harness_even_when_the_registry_is_down(
    og, role_file, capsys, monkeypatch, cmd
) -> None:
    loop_yml(CONFIG + OFF)

    def down(agent: str) -> str:
        raise omnigent_agent.Fail("registry timeout")

    monkeypatch.setattr(og, "harness", down)
    assert omnigent_agent.main([cmd, "agy", "t", "b.md", "r.md", "--harness", "agy"]) != 0
    assert "harnesses: {agy: off}" in capsys.readouterr().err
    assert made(og) == []


def test_harness_off_run_refuses_too(og, role_file, capsys) -> None:
    loop_yml(CONFIG + OFF)
    assert omnigent_agent.main(["run", "agy", "t", "b.md", "r.md", "--harness", "agy"]) != 0
    assert "harnesses: {agy: off}" in capsys.readouterr().err
    assert made(og) == []
