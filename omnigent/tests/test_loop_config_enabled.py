"""loop_config.py (#4595): the operational `loop.enabled` and `loop.guards.{push_merge,heavy_run}`: validated strictly
(a bool, never empty, a known guard), refused in `.gatekeeper.yml`, resolved deepest layer first with a guard falling
back to `loop.enabled`, and `check` noting the deprecated `Engineering loop: off` line."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from test_loop_config_targets import LC, SCRIPT, check, layered


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


@pytest.fixture
def plain(tmp_path: Path) -> Path:
    """A checkout-shaped directory for the pure resolver tests: no `git init`, since they read no repo."""
    root = tmp_path / "repo"
    root.mkdir()
    return root


def validate(text: str) -> dict[str, Any]:
    return LC.validate(LC.parse(text, "loop.yml"), "loop.yml", "repo")


def test_valid_values_pass() -> None:
    data = validate(
        "loop:\n  enabled: false\n  guards:\n    push_merge: true\n    heavy_run: false\n"
    )
    assert data["loop"]["enabled"] is False and data["loop"]["guards"]["heavy_run"] is False


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("loop:\n  enabled: maybe\n", "loop.enabled: 'maybe' is not true or false"),
        ("loop:\n  enabled: 1\n", "loop.enabled: 1 is not true or false"),
        ("loop:\n  enabled: yes-please\n", "is not true or false"),
        ("loop:\n  enabled:\n", "loop.enabled: must be true or false, not empty"),
        ("loop:\n  enabled: ~\n", "loop.enabled: must be true or false, not empty"),
        (
            "loop:\n  guards:\n    push_merge: ~\n",
            "loop.guards.push_merge: must be true or false, not empty",
        ),
        (
            "loop:\n  guards:\n    heavy_run:\n",
            "loop.guards.heavy_run: must be true or false, not empty",
        ),
        ("loop:\n  guards:\n", "loop.guards: must be a map of true or false, not empty"),
        ("loop:\n  guards:\n    hold: false\n", "loop.guards.hold: unknown key"),
        ("loop:\n  guards:\n    hold:\n", "loop.guards.hold: unknown key"),
        ("loop:\n  guards:\n    secret_env: false\n", "loop.guards.secret_env: unknown key"),
        (
            "loop:\n  guards:\n    push_merge: 'false'\n",
            "loop.guards.push_merge: 'false' is not true or false",
        ),
        ("loop:\n  guards: [push_merge]\n", "loop.guards: must be a map"),
    ],
)
def test_validation_refuses(text: str, named: str) -> None:
    with pytest.raises(LC.ConfigError) as caught:
        validate(text)
    assert named in str(caught.value), str(caught.value)


@pytest.mark.parametrize(
    "text",
    [
        "loop:\n  enabled: false\n",
        "loop:\n  guards:\n    push_merge: false\n",
        "loop:\n  guards: {heavy_run: false}\n",
    ],
)
def test_the_policy_file_refuses_them_as_operational_keys(text: str) -> None:
    with pytest.raises(LC.ConfigError) as caught:
        check(text)
    assert "is an operational key" in str(caught.value), str(caught.value)


def test_enabled_defaults_to_true_and_the_deepest_layer_wins(tmp_path: Path, plain: Path) -> None:
    home = tmp_path / "home"
    assert LC.loop_enabled(layered(home, plain)) == (True, "defaults")
    config = layered(home, plain, setup="loop:\n  enabled: false\n")
    assert LC.loop_enabled(config) == (False, str(home / ".agents" / "loop.yml"))
    config = layered(home, plain, repo="loop:\n  enabled: true\n")
    assert LC.loop_enabled(config) == (True, str(plain / ".agents" / "loop.yml"))
    config = layered(home, plain, checkout="loop:\n  enabled: false\n")
    assert LC.loop_enabled(config) == (False, str(plain / ".agents" / "loop.local.yml"))


def test_a_guard_falls_back_to_enabled_and_its_own_value_beats_any_layers_enabled(
    tmp_path: Path, plain: Path
) -> None:
    home = tmp_path / "home"
    config = layered(home, plain, machine="loop:\n  enabled: false\n")
    machine = str(home / ".agents" / "loop.local.yml")
    assert LC.guard_enabled(config, "push_merge") == (False, machine)
    assert LC.guard_enabled(config, "heavy_run") == (False, machine)
    config = layered(home, plain, setup="loop:\n  guards:\n    heavy_run: true\n")
    assert LC.guard_enabled(config, "heavy_run") == (True, str(home / ".agents" / "loop.yml"))
    assert LC.guard_enabled(config, "push_merge") == (False, machine)
    config = layered(home, plain, checkout="loop:\n  guards:\n    push_merge: true\n")
    assert LC.guard_enabled(config, "push_merge") == (
        True,
        str(plain / ".agents" / "loop.local.yml"),
    )
    assert LC.guard_enabled(LC.load_config(None, home=tmp_path / "empty"), "push_merge") == (
        True,
        "defaults",
    )


def test_an_unknown_guard_name_is_a_programming_error(tmp_path: Path, plain: Path) -> None:
    with pytest.raises(ValueError, match="unknown guard"):
        LC.guard_enabled(layered(tmp_path / "home", plain), "hold")


def _cli(repo: Path, home: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["uv", "run", "-q", "--script", str(SCRIPT), "check", "--repo", str(repo)],
        capture_output=True,
        text=True,
        env={**os.environ, "HOME": str(home)},
        check=False,
        timeout=300,
    )


@pytest.mark.slow  # runs the script through uv
@pytest.mark.parametrize("name", ["AGENTS.local.md", "CLAUDE.local.md"])
def test_check_notes_the_deprecated_line_without_failing(
    tmp_path: Path, repo: Path, name: str
) -> None:
    (repo / name).write_text("# mine\nEngineering loop: off\n")
    done = _cli(repo, tmp_path / "home")
    assert done.returncode == 0, done.stderr
    assert f"deprecated: `Engineering loop: off` in {name}" in done.stderr
    assert ".agents/loop.local.yml" in done.stderr


@pytest.mark.slow  # runs the script through uv
def test_check_is_silent_without_the_line(tmp_path: Path, repo: Path) -> None:
    (repo / "CLAUDE.local.md").write_text("Engineering loop: on\nthe loop off on Fridays\n")
    done = _cli(repo, tmp_path / "home")
    assert done.returncode == 0 and "deprecated" not in done.stderr


@pytest.mark.slow  # runs the script through uv
def test_check_reads_the_main_checkouts_local_file_from_a_linked_worktree(
    tmp_path: Path, repo: Path
) -> None:
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "x",
        ],
        check=True,
    )
    wt = tmp_path / "wt"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", str(wt)], check=True)
    (repo / "CLAUDE.local.md").write_text("Engineering loop: off\n")
    done = _cli(wt, tmp_path / "home")
    assert done.returncode == 0 and "deprecated: `Engineering loop: off`" in done.stderr


def test_an_unknown_empty_guard_reports_only_the_unknown_key() -> None:
    with pytest.raises(LC.ConfigError) as caught:
        validate("loop:\n  guards:\n    hold:\n")
    assert "not empty" not in str(caught.value)


@pytest.mark.slow  # runs the script through uv
def test_check_notes_a_symlinked_checkout_once(tmp_path: Path, repo: Path) -> None:
    (repo / "CLAUDE.local.md").write_text("Engineering loop: off\n")
    link = tmp_path / "link"
    link.symlink_to(repo)
    done = _cli(link, tmp_path / "home")
    assert done.returncode == 0, done.stderr
    assert done.stderr.count("deprecated:") == 1
