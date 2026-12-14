"""loop_config.py: `host.heavy_wrapper` is `none` or a command prefix a shell can split, set only in the machine layer,
~/.agents/loop.local.yml (#4239)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "skills"
    / "omnigent-agents"
    / "scripts"
    / "loop_config.py"
)
MACHINE = "~/.agents/loop.local.yml"


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("loop_config_heavy_wrapper", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


LC = _load()


@pytest.mark.parametrize(
    "value", ["none", "nice -n 10", "systemd-run --user --scope -p 'MemoryMax=6G' --"]
)
def test_the_machine_layer_takes_none_or_a_command_prefix(value: str) -> None:
    block = {"host": {"heavy_wrapper": value}}
    assert LC.validate(block, MACHINE, "machine") == block


@pytest.mark.parametrize(
    ("value", "said"),
    [
        ("", "host.heavy_wrapper: must be `none` or a command prefix"),
        ("   ", "host.heavy_wrapper: must be `none` or a command prefix"),
        (5, "host.heavy_wrapper: must be `none` or a command prefix"),
        (["nice", "-n", "10"], "host.heavy_wrapper: must be `none` or a command prefix"),
        (
            "wrap --p='unclosed",
            "host.heavy_wrapper: \"wrap --p='unclosed\" can't be split as a command",
        ),
    ],
)
def test_a_value_off_its_form_is_refused_naming_the_key(value: Any, said: str) -> None:
    with pytest.raises(LC.ConfigError) as refused:
        LC.validate({"host": {"heavy_wrapper": value}}, MACHINE, "machine")
    assert said in str(refused.value)


@pytest.mark.parametrize("layer", ["setup", "repo", "checkout"])
def test_every_other_layer_refuses_it(layer: str) -> None:
    with pytest.raises(LC.ConfigError, match=r"host: describes one machine"):
        LC.validate({"host": {"heavy_wrapper": "none"}}, f"<{layer}>", layer)


def test_check_refuses_an_unsplittable_wrapper_in_the_machine_file(tmp_path: Path) -> None:
    """`loop_config.py check`, the command pre-commit runs, reads the machine file under HOME."""
    home = tmp_path / "home"
    (home / ".agents").mkdir(parents=True)
    (home / ".agents" / "loop.local.yml").write_text('host:\n  heavy_wrapper: "wrap \'unclosed"\n')
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    ran = subprocess.run(
        [sys.executable, str(SCRIPT), "check"],
        cwd=repo,
        env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode != 0 and "can't be split as a command" in ran.stdout + ran.stderr, (
        ran.stdout + ran.stderr
    )
    (home / ".agents" / "loop.local.yml").write_text("host:\n  heavy_wrapper: none\n")
    ran = subprocess.run(
        [sys.executable, str(SCRIPT), "check"],
        cwd=repo,
        env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
