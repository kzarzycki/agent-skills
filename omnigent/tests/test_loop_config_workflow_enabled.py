"""loop_config.py: `workflow.enabled` is the loop's switch, a boolean in every layer (#4595); the prose line
`Engineering loop: off` is read by nothing and refused by `check`."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "agents"
    / "skills"
    / "orchestrating-agents"
    / "scripts"
    / "loop_config.py"
)


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("loop_config_workflow_enabled", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


LC = _load()
LAYERS = [
    ("~/.agents/loop.yml", "setup"),
    ("~/.agents/loop.local.yml", "machine"),
    (".agents/loop.yml", "repo"),
    (".agents/loop.local.yml", "checkout"),
]


@pytest.mark.parametrize(("where", "layer"), LAYERS)
@pytest.mark.parametrize("value", [True, False])
def test_workflow_enabled_boolean_is_valid_in_every_layer(
    where: str, layer: str, value: bool
) -> None:
    assert (
        LC.validate({"workflow": {"enabled": value}}, where, layer)["workflow"]["enabled"] is value
    )


@pytest.mark.parametrize(("where", "layer"), LAYERS)
@pytest.mark.parametrize("value", ["false", "off", 0, 1, [], "no"])
def test_workflow_enabled_non_boolean_is_refused_in_every_layer(
    where: str, layer: str, value: Any
) -> None:
    with pytest.raises(LC.ConfigError) as refused:
        LC.validate({"workflow": {"enabled": value}}, where, layer)
    assert "workflow.enabled" in str(refused.value) and "not true or false" in str(refused.value)


def test_workflow_enabled_unset_is_no_error() -> None:
    assert (
        "enabled"
        not in LC.validate({"workflow": {"max_passes": 2}}, ".agents/loop.yml", "repo")["workflow"]
    )


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)  # a minimal checkout root, no git process
    return repo


def _check(repo: Path, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    return subprocess.run(
        [sys.executable, str(SCRIPT), "check", "--repo", str(repo)],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": __import__("os").environ["PATH"], "HOME": str(home)},
    )


@pytest.mark.slow  # spawns loop_config.py as a subprocess (coding-standards: a test that spawns a process)
def test_workflow_enabled_false_in_the_checkouts_loop_yml_passes_check(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / ".agents").mkdir()
    (repo / ".agents" / "loop.local.yml").write_text("workflow:\n  enabled: false\n")
    done = _check(repo, tmp_path)
    assert done.returncode == 0, done.stderr


@pytest.mark.slow  # spawns loop_config.py as a subprocess (coding-standards: a test that spawns a process)
@pytest.mark.parametrize("name", ["AGENTS.local.md", "CLAUDE.local.md"])
def test_engineering_loop_off_refused_by_check(tmp_path: Path, name: str) -> None:
    repo = _repo(tmp_path)
    (repo / name).write_text("# mine\n\nEngineering loop: off\n")
    done = _check(repo, tmp_path)
    assert done.returncode == 1
    said = done.stderr
    assert "workflow.enabled" in said and ".agents/guards.local.yml" in said
    assert "MIGRATING.md" in said and "#4595" in said


@pytest.mark.slow  # spawns loop_config.py as a subprocess (coding-standards: a test that spawns a process)
def test_a_prose_mention_is_not_the_retired_line(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "AGENTS.local.md").write_text("Never write `Engineering loop: off` here.\n")
    assert _check(repo, tmp_path).returncode == 0
