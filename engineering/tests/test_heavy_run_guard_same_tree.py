"""heavy_run_guard.py finds the gatekeeper in each layout it runs from, from its own tree (#4021): a checkout of the
pack, a Claude Code plugin cache entry, a project APM deployed it to, and the copies the repository deploys."""

from __future__ import annotations

import importlib.util
import os
import shutil
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "engineering-hooks" / "hooks" / "heavy_run_guard.py"
GATEKEEPER = Path("skills/gatekeeper/scripts/gatekeeper.py")


def hook_at(path: Path):
    """The hook, copied to `path` and loaded from there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(HOOK, path)
    spec = importlib.util.spec_from_file_location(f"guard_{abs(hash(path))}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def gatekeeper(at: Path, age: float = 0) -> Path:
    script = at / GATEKEEPER
    script.parent.mkdir(parents=True)
    script.write_text("")
    os.utime(script, (time.time() - age,) * 2)
    return script


def first(module, repo: Path | None) -> Path | None:
    return next((p for p in module.gatekeeper_candidates(repo) if p.is_file()), None)


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home whose Claude Code cache holds a gatekeeper of another tree: never the hook's answer."""
    home = tmp_path / "home"
    gatekeeper(home / ".claude/plugins/cache/other/gatekeeper/9.9.9")
    monkeypatch.setenv("HOME", str(home))
    return home


def test_in_a_checkout_it_finds_the_checkouts_gatekeeper(tmp_path: Path) -> None:
    pack = tmp_path / "pack"
    module = hook_at(pack / "engineering-hooks/hooks/heavy_run_guard.py")
    expected = gatekeeper(pack / "gatekeeper")
    assert first(module, None) == expected


def test_in_a_plugin_cache_entry_it_finds_the_newest_gatekeeper_of_its_marketplace(
    tmp_path: Path,
) -> None:
    marketplace = tmp_path / "plugins/cache/kzarzycki-agent-skills"
    module = hook_at(marketplace / "engineering-hooks/0.2.0/hooks/heavy_run_guard.py")
    gatekeeper(marketplace / "gatekeeper/0.1.0", age=200)
    newest = gatekeeper(marketplace / "gatekeeper/0.2.0", age=100)
    assert first(module, None) == newest


def test_deployed_by_apm_it_finds_the_skill_apm_deployed_beside_it(tmp_path: Path) -> None:
    project = tmp_path / "project"
    module = hook_at(project / ".claude/hooks/engineering-hooks/hooks/heavy_run_guard.py")
    expected = gatekeeper(project / ".claude")
    assert first(module, None) == expected


@pytest.mark.parametrize("deploy", [".claude", ".agents", "gatekeeper"])
def test_it_finds_a_copy_the_repository_deploys(deploy: str, tmp_path: Path) -> None:
    module = hook_at(tmp_path / "far/away/elsewhere/x/hooks/heavy_run_guard.py")
    repo = tmp_path / "repo"
    expected = gatekeeper(repo / deploy)
    assert first(module, repo) == expected


def test_with_none_in_its_tree_it_finds_none_and_reads_no_other_trees_cache(tmp_path: Path) -> None:
    """With no gatekeeper found the hook treats the run as cloud-routed, never allowed on a guess."""
    module = hook_at(tmp_path / "far/away/elsewhere/x/hooks/heavy_run_guard.py")
    assert first(module, tmp_path / "repo") is None
