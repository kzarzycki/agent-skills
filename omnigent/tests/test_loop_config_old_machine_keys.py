"""loop_config.py: the machine keys the resources package took over (`host.heavy_wrapper`, `host.min_available_mb`,
`host.max_swap_used_mb`, `host.load_wait_seconds`) are refused, even blank, with one line naming their new home
(#4757, #4761's rule)."""

from __future__ import annotations

import importlib.util
import shutil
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
MACHINE = "~/.agents/loop.local.yml"


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("loop_config_old_machine_keys", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


LC = _load()


OLD = {
    "heavy_wrapper": "GATEKEEPER_RUN_PREFIX",
    "min_available_mb": "`queue.memory.min_available_mb`",
    "max_swap_used_mb": "`queue.memory.max_swap_used_mb`",
    "load_wait_seconds": "remove it",
}


@pytest.mark.parametrize("value", ["none", "nice -n 10", 2048, 0, None])
@pytest.mark.parametrize("key", list(OLD))
def test_old_machine_key_is_refused_naming_its_new_home(key: str, value: Any) -> None:
    with pytest.raises(LC.ConfigError) as refused:
        LC.validate({"host": {"name": "box", key: value}}, MACHINE, "machine")
    said = str(refused.value)
    assert (
        f"host.{key} is gone (#4757): moved to" in said
        and OLD[key] in said
        and "MIGRATING.md" in said
    )


def test_old_machine_key_absent_leaves_the_host_block_valid() -> None:
    block = {"host": {"name": "box", "max_load": 8, "placement": "manual"}}
    assert LC.validate(block, MACHINE, "machine") == block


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


# `loop_config.py check`, the command pre-commit runs, in a process of its own
@pytest.mark.slow
@pytest.mark.parametrize("key", list(OLD))
def test_old_machine_key_in_the_machine_file_fails_check_with_one_line(
    tmp_path: Path, empty_repo: Path, key: str
) -> None:
    ran = check(tmp_path, empty_repo, f"host:\n  max_load: 8\n  {key}:\n")
    out = ran.stdout + ran.stderr
    assert ran.returncode != 0 and f"host.{key} is gone (#4757)" in out and OLD[key] in out, out


@pytest.mark.slow
def test_old_machine_key_absent_passes_check(tmp_path: Path, empty_repo: Path) -> None:
    ran = check(tmp_path, empty_repo, "host:\n  max_load: 8\n")
    assert ran.returncode == 0, ran.stdout + ran.stderr
