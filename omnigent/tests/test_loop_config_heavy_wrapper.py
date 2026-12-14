"""loop_config.py: `host.heavy_wrapper` is `none` or a command prefix a shell can split, set only in the machine layer,
~/.agents/loop.local.yml (#4239)."""

from __future__ import annotations

import importlib.util
import shutil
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
        ("\u00a0", "host.heavy_wrapper: must be `none` or a command prefix"),
        (5, "host.heavy_wrapper: must be `none` or a command prefix"),
        (["nice", "-n", "10"], "host.heavy_wrapper: must be `none` or a command prefix"),
        (None, "host.heavy_wrapper: must be `none` or a command prefix"),
        (
            "wrap --p='unclosed",
            "host.heavy_wrapper: \"wrap --p='unclosed\" can't be split as a command",
        ),
        ("''", "host.heavy_wrapper: \"''\" names no command to run"),
        ("'' --flag", "host.heavy_wrapper: \"'' --flag\" names no command to run"),
        ("\x00", "host.heavy_wrapper: '\\x00' holds a NUL byte"),
        ("nice\x00 -n 5", "holds a NUL byte"),
    ],
)
def test_a_value_off_its_form_is_refused_naming_the_key(value: Any, said: str) -> None:
    with pytest.raises(LC.ConfigError) as refused:
        LC.validate({"host": {"heavy_wrapper": value}}, MACHINE, "machine")
    assert said in str(refused.value)


def test_a_host_block_without_the_key_is_valid() -> None:
    assert LC.validate({"host": {"max_load": 8}}, MACHINE, "machine") == {"host": {"max_load": 8}}


@pytest.mark.parametrize("layer", ["setup", "repo", "checkout"])
def test_every_other_layer_refuses_it(layer: str) -> None:
    with pytest.raises(LC.ConfigError, match=r"host: describes one machine"):
        LC.validate({"host": {"heavy_wrapper": "none"}}, f"<{layer}>", layer)


@pytest.fixture(scope="session")
def empty_repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One `git init`ed repo for the session, which each `check` copies."""
    repo = tmp_path_factory.mktemp("template") / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    return repo


def check(tmp_path: Path, template: Path, machine: str) -> subprocess.CompletedProcess[str]:
    """`loop_config.py check`, the command pre-commit runs, in a copy of the empty repo with `machine` as this
    machine's ~/.agents/loop.local.yml under a HOME of its own."""
    home = tmp_path / "home"
    (home / ".agents").mkdir(parents=True, exist_ok=True)
    (home / ".agents" / "loop.local.yml").write_text(machine)
    repo = tmp_path / "repo"
    if not repo.exists():
        shutil.copytree(template, repo)
    return subprocess.run(
        [sys.executable, str(SCRIPT), "check"],
        cwd=repo,
        env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )


# each starts `loop_config.py check` in a process of its own
@pytest.mark.slow
@pytest.mark.parametrize(
    ("line", "said"),
    [
        ('heavy_wrapper: "wrap \'unclosed"', "can't be split as a command"),
        ("heavy_wrapper: \"''\"", "names no command to run"),
        ("heavy_wrapper:", "must be `none` or a command prefix"),
        ("heavy_wrapper: null", "must be `none` or a command prefix"),
        ("heavy_wrapper: ~", "must be `none` or a command prefix"),
    ],
)
def test_check_refuses_a_wrapper_off_its_form_in_the_machine_file(
    tmp_path: Path, empty_repo: Path, line: str, said: str
) -> None:
    ran = check(tmp_path, empty_repo, f"host:\n  {line}\n")
    assert ran.returncode != 0 and said in ran.stdout + ran.stderr, ran.stdout + ran.stderr


@pytest.mark.slow
@pytest.mark.parametrize("line", ["heavy_wrapper: none", "heavy_wrapper: env --", "max_load: 8"])
def test_check_passes_none_a_prefix_and_the_key_left_out(
    tmp_path: Path, empty_repo: Path, line: str
) -> None:
    ran = check(tmp_path, empty_repo, f"host:\n  {line}\n")
    assert ran.returncode == 0, ran.stdout + ran.stderr


BLANK_SIBLINGS = (
    "  name:\n  capabilities:\n  placement:\n  max_load: null\n  min_available_mb: null\n"
    "  max_swap_used_mb: ~\n  load_wait_seconds:\n"
)


@pytest.mark.slow
@pytest.mark.parametrize("wrapper", ["\"sh -c 'exit 19' --\"", "none"])
def test_check_passes_blank_sibling_keys_beside_the_wrapper(
    tmp_path: Path, empty_repo: Path, wrapper: str
) -> None:
    ran = check(tmp_path, empty_repo, f"host:\n{BLANK_SIBLINGS}  heavy_wrapper: {wrapper}\n")
    assert ran.returncode == 0, ran.stdout + ran.stderr


@pytest.mark.slow
@pytest.mark.parametrize("second", ['"wrap \'unclosed"', "false"])
def test_check_refuses_heavy_wrapper_set_twice(
    tmp_path: Path, empty_repo: Path, second: str
) -> None:
    ran = check(tmp_path, empty_repo, f"host:\n  heavy_wrapper: none\n  heavy_wrapper: {second}\n")
    assert ran.returncode != 0 and "set twice" in ran.stdout + ran.stderr, ran.stdout + ran.stderr
