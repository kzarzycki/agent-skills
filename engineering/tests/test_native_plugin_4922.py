"""The packs install as plain skills on every apm a consumer runs, never as native plugins (#4922).

apm 0.39 reads a package's `apm.yml` as an APM package only when the package has a `.apm/` directory or declares a
dependency; with neither (`dependencies.apm: []`), a `.claude-plugin/plugin.json` beside it makes the package a native
plugin, deployed under `.agents/plugins/` and listed in `.claude/settings.json`, which worktrees and `claude -p` runs do
not load, and which leaves no `.agents/skills/guards/` for `hook_sync.py` to point the pre-push hooks at."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml

from engineering.tests.test_consumer_e2e import (
    REPOSITORY,
    _installed_skills,
    _isolated_env,
    _publish,
    _run,
)
from engineering.tests.test_two_target_install import _apm

# the packs that declare no dependency, so apm 0.39 decided their type from `.claude-plugin/`
LEAF_PACKS = ["guards", "resources", "agents", "gatekeeper"]
APM_RELEASES = ["0.33.0", "0.39.2"]


def _declares_dependency(manifest: dict) -> bool:
    return any(manifest["dependencies"].get(kind) for kind in ("apm", "mcp"))


def test_every_pack_with_a_plugin_manifest_is_an_apm_package_to_apm_039() -> None:
    """apm 0.39's own rule: `.apm/` beside apm.yml, or a declared dependency (an empty list is none)."""
    checked = 0
    for manifest in REPOSITORY.glob("*/apm.yml"):
        package = manifest.parent
        if not (package / ".claude-plugin" / "plugin.json").is_file():
            continue
        checked += 1
        data = yaml.safe_load(manifest.read_text())
        assert (package / ".apm").is_dir() or _declares_dependency(data), (
            f"{package.name}: apm 0.39 would install it as a native plugin; add a `.apm/` directory"
        )
    assert checked >= len(LEAF_PACKS)
    for name in LEAF_PACKS:
        assert (REPOSITORY / name / ".apm").is_dir(), name


@pytest.mark.slow
@pytest.mark.needs_tool("uv")
@pytest.mark.parametrize("release", APM_RELEASES)
def test_the_leaf_packs_install_as_plain_skills_without_a_native_plugin(
    tmp_path: Path, release: str
) -> None:
    apm = _apm(tmp_path, release)
    env = _isolated_env(tmp_path)
    source = tmp_path / "source"
    source.mkdir()
    for name in LEAF_PACKS:
        shutil.copytree(
            REPOSITORY / name,
            source / name,
            ignore=shutil.ignore_patterns("__pycache__", "tests"),
        )
    _publish(tmp_path, env, source)

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    refs = [
        {
            "git": f"kzarzycki/agent-skills/{name}",
            "ref": f"{name}-v{yaml.safe_load((REPOSITORY / name / 'apm.yml').read_text())['version']}-dev",
        }
        for name in LEAF_PACKS
    ]
    (consumer / "apm.yml").write_text(
        yaml.safe_dump(
            {
                "name": "leaf-consumer",
                "version": "1.0.0",
                "targets": ["claude", "codex", "antigravity"],
                "dependencies": {"apm": refs, "mcp": []},
            },
            sort_keys=False,
        )
    )

    _run([str(apm), "install"], cwd=consumer, env=env)

    expected = {
        path.parent.name
        for name in LEAF_PACKS
        for path in (REPOSITORY / name).glob("skills/*/SKILL.md")
    }
    assert {"guards", "agent-limits", "orchestrating-agents", "gatekeeper"} <= expected
    assert _installed_skills(consumer, ".agents") == expected
    assert _installed_skills(consumer, ".claude") == expected
    assert not (consumer / ".agents" / "plugins").exists()
    settings = consumer / ".claude" / "settings.json"
    if settings.is_file():
        assert not json.loads(settings.read_text()).get("enabledPlugins")
    assert not (consumer / ".github" / "copilot" / "settings.json").exists()
    guards = consumer / ".agents" / "skills" / "guards" / "scripts"
    assert {"push_merge_guard.py", "hold_guard.py"} <= {p.name for p in guards.iterdir()}
