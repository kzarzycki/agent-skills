from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import yaml

from engineering.tests.test_consumer_e2e import (
    PACKAGE,
    _copy_package,
    _dependencies,
    _expected_skills,
    _file_manifest,
    _isolated_env,
    _publish,
    _run,
    _write_manifest,
)

FIXTURE_REPOSITORY = Path(__file__).parent / "fixture-repository"
LOCAL_MARKDOWN_REFERENCE = re.compile(r"\[[^\]]+\]\(([^)]+\.md)(?:#[^)]+)?\)")


@dataclass(frozen=True)
class TargetAdapter:
    name: str
    catalog_path: Path
    # apm 0.38.1+ installs a package it reads as a whole Claude plugin (gatekeeper) into `.agents/plugins/<name>/`, and
    # Claude loads that plugin's skills beside the loose ones (#2284).
    plugin_skills: str | None = None

    def catalog(self, root: Path) -> SkillCatalog:
        plugins = tuple(sorted(root.glob(self.plugin_skills))) if self.plugin_skills else ()
        return SkillCatalog(root / self.catalog_path, plugins)


CLAUDE = TargetAdapter("claude", Path(".claude/skills"), ".agents/plugins/*/skills")
CODEX = TargetAdapter("codex", Path(".agents/skills"))
# Antigravity reads `.agents/skills/` as Codex does (#3764); APM names the target `antigravity` and rejects `agy`.
ANTIGRAVITY = TargetAdapter("antigravity", Path(".agents/skills"))
ALL_TARGETS = ("claude", "codex", "antigravity")


def file_manifest(root: Path) -> dict[str, str]:
    """Every file under root by its sha256, bytecode left out; a skill's `scripts/.gitignore` deploys with it (#3786)."""
    return _file_manifest(root)


@dataclass(frozen=True)
class SkillCatalog:
    root: Path
    plugins: tuple[Path, ...] = ()

    @property
    def roots(self) -> tuple[Path, ...]:
        return (self.root, *self.plugins)

    @property
    def skill_names(self) -> set[str]:
        return {path.parent.name for root in self.roots for path in root.glob("*/SKILL.md")}

    @property
    def manifest(self) -> dict[str, str]:
        return {path: digest for root in self.roots for path, digest in file_manifest(root).items()}

    @property
    def script_manifest(self) -> dict[str, str]:
        return {path: digest for path, digest in self.manifest.items() if "/scripts/" in f"/{path}"}

    def skill_root(self, skill_name: str) -> Path:
        return next(
            (root / skill_name for root in self.plugins if (root / skill_name).is_dir()),
            self.root / skill_name,
        )

    def file_bytes(self, skill_name: str, relative_path: str = "SKILL.md") -> bytes:
        return (self.skill_root(skill_name) / relative_path).read_bytes()


@dataclass(frozen=True)
class InstalledFixture:
    consumer: Path
    expected_skills: set[str]
    global_catalogs_before: dict[str, dict[str, str]]
    global_catalogs_after: dict[str, dict[str, str]]

    def catalog(self, adapter: TargetAdapter) -> SkillCatalog:
        return adapter.catalog(self.consumer)

    def lock_targets(self) -> tuple[list[str], dict[str, list[str]]]:
        """The targets the install served, from its lockfile: the consumer's (`manifest_targets`), and each skill
        package's (`package_targets`). Codex and Antigravity deploy to the same `.agents/skills/`, so only the
        lockfile tells one target's copy from the other's."""
        lock = yaml.safe_load((self.consumer / "apm.lock.yaml").read_text())
        packages = {
            item["name"]: sorted(item.get("package_targets", []))
            for item in lock["dependencies"]
            if any("/skills/" in path for path in item.get("deployed_files", []))
        }
        return sorted(lock["manifest_targets"]), packages


def source_manifest() -> dict[str, str]:
    """Every skill file an install deploys: engineering's and those of the packages it depends on. APM deploys
    skills into one directory, so a folder name two packages hold is deployed from the last one only, whole, and a
    folder with no SKILL.md (engineering's old-path forwarders) is no skill, so APM deploys nothing from it."""
    deployed: dict[str, dict[str, str]] = {}
    for package in (PACKAGE, *_dependencies()):
        skills = package / "skills"
        if not skills.is_dir():  # guards-hooks ships no skill
            continue
        for folder in sorted(path.parent for path in skills.glob("*/SKILL.md")):
            deployed[folder.name] = {
                f"{folder.name}/{path}": digest for path, digest in file_manifest(folder).items()
            }
    return {path: digest for files in deployed.values() for path, digest in files.items()}


def _catalog_state(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    return file_manifest(root)


def _global_catalogs() -> dict[str, dict[str, str]]:
    home = Path.home()
    codex_home = Path(os.environ.get("CODEX_HOME", home / ".codex"))
    roots = {
        "claude": home / ".claude" / "skills",
        "agents": home / ".agents" / "skills",
        "codex": codex_home / "skills",
    }
    return {name: _catalog_state(root) for name, root in roots.items()}


def assert_catalog_matches(source: dict[str, str], catalog: SkillCatalog) -> None:
    actual = catalog.manifest
    missing = sorted(source.keys() - actual.keys())
    extra = sorted(actual.keys() - source.keys())
    changed = sorted(path for path in source.keys() & actual.keys() if source[path] != actual[path])
    assert not (missing or extra or changed), (
        f"catalog mismatch: missing={missing}, extra={extra}, changed={changed}"
    )


def pack_catalog(tmp_path: Path) -> Path:
    env = _isolated_env(tmp_path)
    package_copy = _copy_package(tmp_path / "source")
    _publish(tmp_path, env, tmp_path / "source")
    pack_dir = tmp_path / "packed"
    _run(["apm", "pack", "--output", str(pack_dir)], cwd=package_copy, env=env)
    manifests = list(pack_dir.rglob("plugin.json"))
    assert len(manifests) == 1
    return manifests[0].parent


def install_fixture(tmp_path: Path, targets: tuple[str, ...] = ALL_TARGETS) -> InstalledFixture:
    """Installs the engineering package into a copy of the fixture repository for exactly `targets`: the consumer's
    manifest and `--target` both name them, so a target a package leaves out of its own `targets:` gets nothing."""
    global_catalogs_before = _global_catalogs()
    env = _isolated_env(tmp_path)
    package_copy = _copy_package(tmp_path / "source")
    _publish(tmp_path, env, tmp_path / "source")
    consumer = tmp_path / "consumer"
    shutil.copytree(FIXTURE_REPOSITORY, consumer)
    _write_manifest(consumer / "apm.yml", {"path": str(package_copy)}, targets)

    _run(["apm", "install", "--target", ",".join(targets)], cwd=consumer, env=env)
    _run(["apm", "compile", "--validate"], cwd=consumer, env=env)

    return InstalledFixture(
        consumer=consumer,
        expected_skills=_expected_skills(),
        global_catalogs_before=global_catalogs_before,
        global_catalogs_after=_global_catalogs(),
    )


def local_reference_failures(catalog_root: Path) -> list[str]:
    failures: list[str] = []
    for document in catalog_root.rglob("*.md"):
        for match in LOCAL_MARKDOWN_REFERENCE.finditer(document.read_text()):
            target = match.group(1)
            if target.startswith(("http://", "https://", "./src/")) or "<" in target:
                continue
            if not (document.parent / target).resolve().is_file():
                failures.append(f"{document.relative_to(catalog_root)} -> {target}")
    return sorted(failures)
