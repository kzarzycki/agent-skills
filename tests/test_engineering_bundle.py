"""Installing `engineering` brings no `chief-of-staff` file; a project that wants it declares it beside (#5307)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml

from engineering.tests.test_consumer_e2e import (
    PACKAGE,
    REPOSITORY,
    SLUG,
    _copy_package,
    _dependencies,
    _installed_skills,
    _isolated_env,
    _no_bytecode,
    _publish,
    _run,
    _write_manifest,
)

CHIEF = "chief-of-staff"


def test_neither_engineering_manifest_pulls_in_chief_of_staff() -> None:
    """APM reads `apm.yml`, a Claude Code plugin install reads `plugin.json`: both must leave it out."""
    plugin = json.loads((PACKAGE / ".claude-plugin" / "plugin.json").read_text())

    assert CHIEF not in [package.name for package in _dependencies()]
    assert CHIEF not in plugin["dependencies"]


def _chief_files(consumer: Path) -> list[str]:
    """Every installed file with `chief-of-staff` in its path, in any target's folder or APM's module cache. The cache
    of `engineering` itself is left out: it holds that package's old-path forwarder scripts, which are no skill."""
    own = f"apm_modules/{SLUG}/engineering/"
    return sorted(
        name
        for path in consumer.rglob("*")
        if path.is_file()
        and CHIEF in (name := path.relative_to(consumer).as_posix())
        and not name.startswith(own)
    )


@pytest.mark.slow
@pytest.mark.needs_tool("apm")
def test_chief_of_staff_is_installed_only_when_a_project_declares_it(tmp_path: Path) -> None:
    env = _isolated_env(tmp_path)
    source = tmp_path / "source"
    _copy_package(source)
    shutil.copytree(REPOSITORY / CHIEF, source / CHIEF, dirs_exist_ok=True, ignore=_no_bytecode)
    _publish(tmp_path, env, source)
    version = yaml.safe_load((PACKAGE / "apm.yml").read_text())["version"]
    engineering = {"git": f"{SLUG}/engineering", "ref": f"engineering-v{version}-dev"}

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _write_manifest(consumer / "apm.yml", engineering)
    _run(["apm", "install"], cwd=consumer, env=env)

    assert "engineering-loop" in _installed_skills(consumer, ".claude")
    assert _chief_files(consumer) == []
    assert CHIEF not in (consumer / "apm.lock.yaml").read_text()

    manifest = yaml.safe_load((consumer / "apm.yml").read_text())
    manifest["dependencies"]["apm"].append(
        {"git": f"{SLUG}/{CHIEF}", "ref": f"{CHIEF}-v{version}-dev", "skills": [CHIEF]}
    )
    (consumer / "apm.yml").write_text(yaml.safe_dump(manifest, sort_keys=False))
    _run(["apm", "install"], cwd=consumer, env=env)

    for target in (".claude", ".agents"):
        assert {CHIEF, "engineering-loop"} <= _installed_skills(consumer, target)
