from __future__ import annotations

import copy
import functools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath
from typing import Literal

import yaml

from capability_pack.model import (
    FileHash,
    Provenance,
    QualificationResult,
    SourceMapping,
)
from capability_pack.provenance import hash_files, load_provenance, write_provenance
from capability_pack.summary import render_summary

VENDIR_MANIFEST = "vendir.yml"
VENDIR_LOCK = "vendir.lock.yml"
INTAKE_LEDGER = "upstream-intake.yml"
TIMEOUT_VARIABLE = "QUALIFY_TIMEOUT"

_FALLBACK_GIT_LOCAL_ENV_VARS: frozenset[str] = frozenset(
    {
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
        "GIT_CONFIG",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_PARAMETERS",
        "GIT_DIR",
        "GIT_GRAFT_FILE",
        "GIT_IMPLICIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_NO_REPLACE_OBJECTS",
        "GIT_OBJECT_DIRECTORY",
        "GIT_PREFIX",
        "GIT_REPLACE_REF_BASE",
        "GIT_SHALLOW_FILE",
        "GIT_WORK_TREE",
    }
)


@functools.lru_cache(maxsize=1)
def _git_local_env_vars() -> frozenset[str]:
    """Repo-local Git env vars that hooks (e.g. pre-push) export and that must not leak into
    subprocesses operating on unrelated temp repositories or vendir clones."""
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "--local-env-vars"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except OSError, subprocess.SubprocessError:
        return _FALLBACK_GIT_LOCAL_ENV_VARS
    parsed = frozenset(line.strip() for line in completed.stdout.splitlines() if line.strip())
    return parsed | _FALLBACK_GIT_LOCAL_ENV_VARS if parsed else _FALLBACK_GIT_LOCAL_ENV_VARS


def _clean_git_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return a copy of ``base`` (default ``os.environ``) without Git's repo-local env vars."""
    source = os.environ if base is None else base
    strip = _git_local_env_vars()
    return {key: value for key, value in source.items() if key not in strip}


class QualificationError(RuntimeError):
    """The staged package could not be reproduced or qualified."""


class ConfigurationError(QualificationError):
    """The package path or vendir policy is invalid."""


class BreakingDriftError(QualificationError):
    """An imported skill disappeared or was renamed upstream."""


class QualificationTimeoutError(QualificationError):
    """A step stopped on ``QUALIFY_TIMEOUT``: the host was too slow, nothing failed."""


class PatchError(QualificationError):
    def __init__(self, patch: str, detail: str) -> None:
        super().__init__(f"patch failed: {patch}: {detail}")
        self.patch = patch
        self.detail = detail


class LicenseDriftError(BreakingDriftError):
    """The upstream legal payload changed and requires explicit review."""


class PortRequiredError(QualificationError):
    """Upstream changed under a tuned skill and the intake ledger has no decision for it."""

    def __init__(
        self, repository: str, old_commit: str, new_commit: str, skills: tuple[tuple[str, str], ...]
    ) -> None:
        names = ", ".join(name for name, _ in skills)
        super().__init__(
            f"upstream changed under tuned skill(s) {names} ({old_commit}..{new_commit}): "
            f"port or decline each delta and record it in {INTAKE_LEDGER}"
        )
        self.repository = repository
        self.old_commit = old_commit
        self.new_commit = new_commit
        self.skills = skills


def _load_upstream_policy(package: Path) -> dict:
    path = package / "upstream.yml"
    if not path.exists():
        return {}
    try:
        return _mapping(yaml.safe_load(path.read_text()), "upstream.yml")
    except yaml.YAMLError as error:
        raise ConfigurationError(f"invalid upstream policy: {error}") from error


def _overlay_entries(package: Path, policy: dict) -> tuple[tuple[Path, Path], ...]:
    entries = []
    for index, raw in enumerate(_sequence(policy.get("owned_overlays", []), "owned_overlays")):
        item = _mapping(raw, f"owned overlay {index}")
        source = _validate_relative_path(str(item.get("source", "")), label="overlay source")
        destination = _validate_relative_path(
            str(item.get("destination", "")), label="overlay destination"
        )
        entries.append((package.joinpath(*source.parts), package.joinpath(*destination.parts)))
    return tuple(entries)


def _overlay_hashes(package: Path, policy: dict) -> tuple[FileHash, ...]:
    canonical_files: list[Path] = []
    for source, _ in _overlay_entries(package, policy):
        if not (source / "SKILL.md").is_file():
            raise ConfigurationError(
                f"owned overlay has no SKILL.md: {source.relative_to(package)}"
            )
        canonical_files.extend(_manifest_files(source))
    return hash_files(package, canonical_files)


def _apply_overlays(stage: Path, package: Path, policy: dict) -> None:
    for source, destination in _overlay_entries(package, policy):
        staged_destination = stage / destination.relative_to(package)
        shutil.rmtree(staged_destination, ignore_errors=True)
        shutil.copytree(source, staged_destination)


def _ledger_decisions(package: Path) -> set[tuple[str, str]]:
    path = package / INTAKE_LEDGER
    if not path.exists():
        return set()
    try:
        entries = _sequence(yaml.safe_load(path.read_text()) or [], INTAKE_LEDGER)
    except yaml.YAMLError as error:
        raise ConfigurationError(f"invalid {INTAKE_LEDGER}: {error}") from error
    decisions = set()
    for index, raw in enumerate(entries):
        entry = _mapping(raw, f"{INTAKE_LEDGER} entry {index}")
        upstream, skill = entry.get("upstream"), entry.get("skill")
        if (
            not re.fullmatch(r"[0-9a-f]{40}", str(upstream))
            or not isinstance(skill, str)
            or entry.get("decision") not in {"ported", "declined"}
            or not str(entry.get("note") or "").strip()
        ):
            raise ConfigurationError(
                f"{INTAKE_LEDGER} entry {index} needs a 40-hex upstream, a skill, "
                "decision ported|declined and a note"
            )
        decisions.add((upstream, skill))
    return decisions


def _require_ported(
    package: Path,
    previous: Provenance,
    source_files: tuple[FileHash, ...],
    source_commit: str,
    tuned: tuple[str, ...],
    mappings: tuple[SourceMapping, ...],
) -> None:
    """Stop an intake that would move the baseline under a tuned skill unreviewed.

    A tuned skill ships owned text, so an upstream change under it no longer reaches
    consumers by itself: someone has to port its meaning or decline it, and the
    ledger records which, per upstream commit.
    """
    if previous.source_commit == source_commit:
        return

    def files(manifest: tuple[FileHash, ...], name: str) -> set[FileHash]:
        return {item for item in manifest if item.path.startswith(f"skills/{name}/")}

    decided = _ledger_decisions(package)
    sources = {PurePosixPath(item.destination_path).name: item for item in mappings}
    pending = tuple(
        (name, sources[name].source_path)
        for name in tuned
        if files(previous.source_files, name) != files(source_files, name)
        and (source_commit, name) not in decided
    )
    if pending:
        raise PortRequiredError(
            sources[pending[0][0]].source_repository,
            previous.source_commit,
            source_commit,
            pending,
        )


def upstream_deltas(error: PortRequiredError) -> dict[str, str]:
    """Return each pending tuned skill's upstream diff between the two commits."""
    temporary = Path(tempfile.mkdtemp(prefix=".engineering-deltas-"))
    env = _clean_git_env()
    try:
        _git_output(["init", "--quiet", str(temporary)], env=env)
        _git_output(
            [
                "fetch",
                "--quiet",
                "--no-tags",
                error.repository,
                error.old_commit,
                error.new_commit,
            ],
            cwd=temporary,
            env=env,
        )
        span = f"{error.old_commit}..{error.new_commit}"
        return {
            name: _git_output(["log", "--format=# %h %s", span, "--", path], cwd=temporary, env=env)
            + "\n\n"
            + _git_output(
                ["diff", error.old_commit, error.new_commit, "--", path], cwd=temporary, env=env
            )
            + "\n"
            for name, path in error.skills
        }
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


def _validate_overlay_reproduction(package: Path, policy: dict) -> None:
    for source, destination in _overlay_entries(package, policy):
        source_state = {
            path.relative_to(source).as_posix(): (path.read_bytes(), path.stat().st_mode & 0o111)
            for path in _manifest_files(source)
        }
        destination_state = {
            path.relative_to(destination).as_posix(): (
                path.read_bytes(),
                path.stat().st_mode & 0o111,
            )
            for path in _manifest_files(destination)
        }
        if source_state != destination_state:
            raise QualificationError(
                f"owned overlay destination differs from canonical source: {destination.relative_to(package)}"
            )


def validate_release_candidate(package_root: Path, tag: str) -> None:
    package = package_root.resolve()
    component = r"(?:0|[1-9]\d*)"
    match = re.fullmatch(
        rf"{re.escape(package.name)}-v({component}\.{component}\.{component})(?:-dev|-next)?", tag
    )
    if not match:
        raise ConfigurationError(
            f"release tag must match {package.name}-vX.Y.Z or {package.name}-vX.Y.Z-dev: {tag}"
        )
    tag_version = match.group(1)
    try:
        apm = _mapping(yaml.safe_load((package / "apm.yml").read_text()), "apm.yml")
        manifest = package / ".claude-plugin" / "plugin.json"
        plugin = (
            _mapping(json.loads(manifest.read_text()), "plugin.json")
            if manifest.is_file()
            else None
        )
    except (OSError, json.JSONDecodeError, yaml.YAMLError) as error:
        raise ConfigurationError(f"invalid package release metadata: {error}") from error
    versions = {"apm.yml": apm.get("version")}
    if plugin is not None:  # an APM-only package (guards-hooks) has no plugin manifest
        versions["plugin.json"] = plugin.get("version")
    mismatched = [name for name, version in versions.items() if version != tag_version]
    if mismatched:
        raise ConfigurationError(f"release tag {tag} does not match {', '.join(mismatched)}")

    repository = Path(_git_output(["rev-parse", "--show-toplevel"], cwd=package))
    changed = _git_output(
        ["diff-tree", "--root", "--no-commit-id", "--name-only", "-r", "HEAD"],
        cwd=repository,
    ).splitlines()
    # Lockstep release (#3156): every released package (directory with `apm.yml` and `changelog.d/`) must share the
    # same version and be tagged on this commit, and any other changed package manifest must be tagged on it too.
    tagged = set(_git_output(["tag", "--points-at", "HEAD"], cwd=repository).split())
    drifted = []
    untagged = []
    released_packages = sorted(
        path
        for path in repository.iterdir()
        if (path / "changelog.d").is_dir() and (path / "apm.yml").is_file()
    )
    for other in released_packages:
        other_version = package_version(other)
        if other_version != tag_version:
            drifted.append(f"{other.name} ({other_version} != {tag_version})")
            continue
        if other.name == package.name:
            continue
        released = f"{other.name}-v{tag_version}"
        if tagged.isdisjoint({released, f"{released}-dev", f"{released}-next"}):
            untagged.append(f"{other.name}/apm.yml ({released} is not tagged on this commit)")
    if drifted:
        raise ConfigurationError(
            "release commit is not in lockstep across packages: " + ", ".join(drifted)
        )
    checked_names = {other.name for other in released_packages} | {package.name}
    for path in sorted(changed):
        name = released_package_of(repository, path)
        if name is None or name in checked_names:
            continue
        version = package_version(repository / name)
        released = f"{name}-v{version}"
        if tagged.isdisjoint({released, f"{released}-dev", f"{released}-next"}):
            untagged.append(f"{path} ({released} is not tagged on this commit)")
    if untagged:
        raise ConfigurationError(
            "release commit changes package manifest(s) it doesn't release: " + ", ".join(untagged)
        )


_RELEASE_FILE = re.compile(r"([^/]+)/(?:\.claude-plugin/plugin\.json|apm\.yml|CHANGELOG\.md)")


def released_package_of(repository: Path, path: str) -> str | None:
    """The package a changed repository path is a release of, or None. A package's Claude Code plugin manifest is a
    release of it as it always was; its `apm.yml` or `CHANGELOG.md` is one only for a released package (a top-level
    directory with both `apm.yml` and `changelog.d/`), which covers an APM-only package (`guards-hooks`) that has
    no plugin manifest. The one place that says which paths a release changes."""
    found = _RELEASE_FILE.fullmatch(path)
    if not found:
        return None
    name = found.group(1)
    if path.endswith("plugin.json"):
        return name
    package = repository / name
    return name if (package / "apm.yml").is_file() and (package / "changelog.d").is_dir() else None


def package_version(package: Path) -> str | None:
    """The version a package releases at: its plugin manifest's, or `apm.yml`'s where it has none."""
    manifest = package / ".claude-plugin" / "plugin.json"
    try:
        if manifest.is_file():
            return json.loads(manifest.read_text()).get("version")
        return yaml.safe_load((package / "apm.yml").read_text()).get("version")
    except OSError, json.JSONDecodeError, yaml.YAMLError, AttributeError:
        return None


def _mapping(value: object, label: str) -> dict:
    if not isinstance(value, dict):
        raise ConfigurationError(f"{label} must be a mapping")
    return value


def _sequence(value: object, label: str) -> list:
    if not isinstance(value, list):
        raise ConfigurationError(f"{label} must be a list")
    return value


def _load_manifest(path: Path) -> dict:
    try:
        config = _mapping(yaml.safe_load(path.read_text()), path.name)
        directories = _sequence(config.get("directories"), f"{path.name} directories")
        for index, raw_directory in enumerate(directories):
            directory = _mapping(raw_directory, f"{path.name} directory {index}")
            if not isinstance(directory.get("path"), str):
                raise ConfigurationError(f"{path.name} directory {index} path must be a string")
            contents = _sequence(
                directory.get("contents"), f"{path.name} directory {index} contents"
            )
            for content_index, raw_content in enumerate(contents):
                content = _mapping(
                    raw_content, f"{path.name} directory {index} content {content_index}"
                )
                for field in ("ignorePaths", "excludePaths", "legalPaths"):
                    values = content.get(field, [])
                    if not isinstance(values, list) or any(
                        not isinstance(value, str) for value in values
                    ):
                        raise ConfigurationError(
                            f"{path.name} {field} in content {content_index} must be a string list"
                        )
        return config
    except FileNotFoundError as error:
        raise ConfigurationError(f"missing vendir manifest: {path.name}") from error
    except yaml.YAMLError as error:
        raise ConfigurationError(f"invalid vendir manifest {path.name}: {error}") from error


def _validate_source_policy(package: Path, config: dict, policy: dict) -> None:
    """Hold a pack with an upstream.yml to the upstream it declares there."""
    if not policy:
        return
    name = package.name
    sources = [
        content.get("git")
        for directory in config["directories"]
        for content in directory["contents"]
    ]
    if not sources or any(not isinstance(source, dict) for source in sources):
        raise ConfigurationError(f"{name} source policy requires Git sources only")
    urls = {source.get("url") for source in sources}
    refs = {source.get("ref") for source in sources}
    tracked_ref = policy.get("tracked_ref")
    valid_refs = all(
        ref == tracked_ref or bool(re.fullmatch(r"[0-9a-f]{40}", str(ref))) for ref in refs
    )
    repository = policy.get("repository")
    if not isinstance(repository, str) or not repository:
        raise ConfigurationError(f"{name} upstream policy declares no repository")
    if urls != {repository} or not valid_refs:
        raise ConfigurationError(
            f"{name} source policy requires {repository} at {tracked_ref} or an exact commit"
        )
    if policy.get("removal_policy") != "block":
        raise ConfigurationError(f"{name} removal_policy must be block")
    declared_aliases = policy.get("aliases", {})
    if not isinstance(declared_aliases, dict):
        raise ConfigurationError(f"{name} aliases must be a mapping")
    mapped_sources = {
        PurePosixPath(directory["path"]).name: content.get("newRootPath")
        for directory in config["directories"]
        for content in directory["contents"]
        if directory["path"].startswith("skills/")
    }
    if any(mapped_sources.get(name) != source for name, source in declared_aliases.items()):
        raise ConfigurationError(f"{name} alias policy differs from vendir mappings")
    managed = set(_managed_skills(config))
    source_leaves = {
        PurePosixPath(content.get("newRootPath", "")).name
        for directory in config["directories"]
        for content in directory["contents"]
        if content.get("newRootPath")
    }
    owned = policy.get("owned_skills", [])
    if not isinstance(owned, list) or any(not isinstance(skill, str) for skill in owned):
        raise ConfigurationError(f"{name} owned_skills must be a list of skill names")
    claimed = sorted(set(owned) & (managed | source_leaves))
    missing = sorted(
        skill for skill in owned if not (package / "skills" / skill / "SKILL.md").is_file()
    )
    if claimed or missing:
        details = []
        if claimed:
            details.append(f"claimed by vendir: {', '.join(claimed)}")
        if missing:
            details.append(f"missing: {', '.join(missing)}")
        raise ConfigurationError(
            f"{name} repository-owned skill policy violated: " + "; ".join(details)
        )


def _source_commit(package: Path) -> str:
    commits = []
    try:
        lock = _mapping(yaml.safe_load((package / VENDIR_LOCK).read_text()), VENDIR_LOCK)
        directories = _sequence(lock.get("directories"), f"{VENDIR_LOCK} directories")
        for raw_directory in directories:
            directory = _mapping(raw_directory, f"{VENDIR_LOCK} directory")
            for raw_content in _sequence(directory.get("contents"), f"{VENDIR_LOCK} contents"):
                content = _mapping(raw_content, f"{VENDIR_LOCK} content")
                if "git" in content:
                    git = _mapping(content["git"], f"{VENDIR_LOCK} git lock")
                    commits.append(git.get("sha"))
    except (OSError, yaml.YAMLError) as error:
        raise ConfigurationError(f"invalid vendir lock {VENDIR_LOCK}: {error}") from error
    if not commits or any(not isinstance(commit, str) for commit in commits):
        raise ConfigurationError("vendir locks contain no Git source commit")
    if len(set(commits)) != 1:
        raise QualificationError("vendir lock Git sources resolved to different commits")
    return commits[0]


def _is_below(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _validate_relative_path(value: str, *, label: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise QualificationError(f"unsafe {label}: {value}")
    return path


def _validate_symlinks(stage: Path) -> None:
    root = stage.resolve()
    for path in stage.rglob("*"):
        if path.is_symlink() and not _is_below(path.resolve(), root):
            relative = path.relative_to(stage).as_posix()
            raise QualificationError(f"symlink escapes staged package: {relative}")


def _header_paths(patch: Path) -> tuple[str, ...]:
    paths: list[str] = []
    try:
        lines = patch.read_text().splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise QualificationError(f"cannot read patch {patch}: {error}") from error
    for line in lines:
        if line.startswith(("--- ", "+++ ")):
            value = line[4:].split("\t", 1)[0].split(" ", 1)[0]
            if value == "/dev/null":
                continue
            if value.startswith(("a/", "b/")):
                value = value[2:]
            paths.append(value)
    if not paths:
        raise QualificationError(f"patch has no file headers: {patch}")
    return tuple(paths)


def _substitution_rules(policy: dict) -> tuple[tuple[str, str], ...]:
    rules = []
    for index, raw in enumerate(_sequence(policy.get("substitutions", []), "substitutions")):
        item = _mapping(raw, f"substitution {index}")
        find, replace = item.get("find"), item.get("replace")
        if not isinstance(find, str) or not find or not isinstance(replace, str):
            raise ConfigurationError(
                f"substitution {index} requires a non-empty find and a replace string"
            )
        rules.append((find, replace))
    return tuple(rules)


def _apply_substitutions(
    stage: Path, inventory: tuple[str, ...], rules: tuple[tuple[str, str], ...]
) -> None:
    """Rewrite literals across the imported inventory, before the ordered patches.

    A rule that matches nothing fails closed: the literal it renames has gone
    from upstream, which is the drift a maintainer has to look at.
    """
    for find, replace in rules:
        matched = False
        for name in inventory:
            for path in _manifest_files(stage / "skills" / name):
                try:
                    content = path.read_text()
                except UnicodeDecodeError, OSError:
                    continue
                if find not in content:
                    continue
                path.write_text(content.replace(find, replace))
                matched = True
        if not matched:
            raise QualificationError(
                f"substitution matched no imported file: upstream no longer contains {find!r}"
            )


def _apply_patches(stage: Path, repository_root: Path) -> None:
    series = stage / "patches" / "series"
    if not series.exists():
        return
    root = stage.resolve()
    for line in series.read_text().splitlines():
        value = line.strip()
        if not value or value.startswith("#"):
            continue
        relative = _validate_relative_path(value, label="patch series path")
        patch = stage.joinpath(*relative.parts)
        if not _is_below(patch.resolve(), root):
            raise QualificationError(f"patch path escapes staged package: {value}")
        for header_path in _header_paths(patch):
            header = _validate_relative_path(header_path, label="patch path")
            destination = stage.joinpath(*header.parts)
            if not _is_below(destination.resolve(strict=False), root):
                raise QualificationError(f"unsafe patch path through symlink: {header_path}")
        try:
            environment = _clean_git_env()
            environment["GIT_CEILING_DIRECTORIES"] = str(repository_root)
            subprocess.run(
                ["git", "apply", "--check", str(patch)],
                cwd=stage,
                env=environment,
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            subprocess.run(
                ["git", "apply", str(patch)],
                cwd=stage,
                env=environment,
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or str(error)).strip()
            raise PatchError(value, detail) from error
        except OSError as error:
            raise PatchError(value, str(error)) from error


def _semver(version: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", version)
    if not match:
        raise ConfigurationError(f"package version is not SemVer: {version}")
    major, minor, patch = (int(value) for value in match.groups())
    return major, minor, patch


def _next_version(version: str, magnitude: str) -> str:
    major, minor, patch = _semver(version)
    if magnitude == "major":
        return f"{major + 1}.0.0"
    if magnitude == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def _version_magnitude(previous: Provenance, source_tag: str | None, added: tuple[str, ...]) -> str:
    pattern = re.compile(r"^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
    new = pattern.fullmatch(source_tag or "")
    if not new:
        # Untagged upstream snapshot: the candidate carries no release to compare
        # against, so the inventory delta sets the magnitude, and no baseline is needed.
        return "minor" if added else "patch"
    old = pattern.fullmatch(previous.source_tag or previous.stable_baseline_tag or "")
    if not old:
        raise QualificationError("stable upstream version baseline is unavailable")
    old_version = tuple(int(value) for value in old.groups())
    new_version = tuple(int(value) for value in new.groups())
    if new_version <= old_version:
        raise QualificationError("candidate stable version is not newer than the baseline")
    if new_version[0] > old_version[0]:
        return "major"
    if added or new_version[1] > old_version[1]:
        return "minor"
    return "patch"


def _released_version(package: Path) -> str | None:
    """The newest `<package>-vX.Y.Z` tag in the repository, if any."""
    try:
        tags = subprocess.run(
            ["git", "tag", "--list", f"{package.name}-v*"],
            cwd=package,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        ).stdout.split()
    except OSError, subprocess.SubprocessError:
        return None
    pattern = re.compile(rf"{re.escape(package.name)}-v(\d+)\.(\d+)\.(\d+)")
    versions = [tuple(map(int, m.groups())) for tag in tags if (m := pattern.fullmatch(tag))]
    return ".".join(map(str, max(versions))) if versions else None


def _update_package_version(stage: Path, magnitude: str, released: str | None) -> str | None:
    apm_path = stage / "apm.yml"
    plugin_path = stage / ".claude-plugin" / "plugin.json"
    if not apm_path.exists() and not plugin_path.exists():
        return None
    apm = _mapping(yaml.safe_load(apm_path.read_text()), "apm.yml")
    plugin = _mapping(json.loads(plugin_path.read_text()), "plugin.json")
    if apm.get("version") != plugin.get("version"):
        raise ConfigurationError("package manifest versions disagree")
    # Bump from the last release, not the working tree, so reruns before a release
    # (port, review, rerun) bump once; keep a version already bumped further.
    current = str(apm["version"])
    proposed = _next_version(released or current, magnitude)
    if released and _semver(current) > _semver(proposed):
        proposed = current
    apm["version"] = proposed
    plugin["version"] = proposed
    apm_path.write_text(yaml.safe_dump(apm, sort_keys=False))
    plugin_path.write_text(json.dumps(plugin, indent=2) + "\n")
    consumer = stage / "tests" / "consumer" / "apm.yml"
    if consumer.exists():
        data = _mapping(yaml.safe_load(consumer.read_text()), "consumer apm.yml")
        for dependency in data.get("dependencies", {}).get("apm", []):
            if dependency.get("git") == "kzarzycki/agent-skills/engineering":
                dependency["ref"] = f"^{proposed}"
        consumer.write_text(yaml.safe_dump(data, sort_keys=False))
    return proposed


def _manifest_files(root: Path) -> list[Path]:
    return [path for path in root.rglob("*") if path.is_file() and not path.is_symlink()]


def _managed_skills(config: dict) -> tuple[str, ...]:
    return tuple(
        sorted(
            parts[1]
            for directory in config["directories"]
            for parts in (PurePosixPath(directory["path"]).parts,)
            if len(parts) == 2 and parts[0] == "skills"
        )
    )


def _excluded_skills(config: dict) -> tuple[str, ...]:
    aliases = set()
    managed = set(_managed_skills(config))
    for directory in config["directories"]:
        destination = PurePosixPath(directory["path"])
        if len(destination.parts) != 2 or destination.parts[0] != "skills":
            continue
        for content in directory["contents"]:
            source = PurePosixPath(content.get("newRootPath", ""))
            if source.parts and source.name != destination.name and source.name not in managed:
                aliases.add(source.name)
    return tuple(sorted(aliases))


def _git_output(
    arguments: list[str],
    *,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    timeout = _timeout()
    try:
        return subprocess.run(
            ["git", *arguments],
            cwd=cwd,
            env=env,
            check=True,
            text=True,
            capture_output=True,
            timeout=timeout,
        ).stdout.strip()
    except subprocess.TimeoutExpired as error:
        raise _timed_out(f"git {arguments[0]}", timeout) from error
    except (OSError, subprocess.SubprocessError) as error:
        raise QualificationError(f"Git command failed: {error}") from error


def _reconcile_inventory(
    stage: Path,
    config: dict,
    owned: tuple[str, ...],
    candidate_commit: str | None = None,
    exclusions: tuple[str, ...] = (),
    skills_path: str | None = None,
) -> tuple[dict, str | None]:
    git_sources = {
        (git.get("url"), git.get("ref"))
        for directory in config["directories"]
        for content in directory["contents"]
        if isinstance((git := content.get("git")), dict)
    }
    if not git_sources:
        return config, None
    if len(git_sources) != 1:
        raise ConfigurationError("vendir inventory sources must use one Git repository and ref")
    repository, ref = next(iter(git_sources))
    if not isinstance(repository, str) or not isinstance(ref, str):
        raise ConfigurationError("vendir inventory Git repository and ref must be strings")
    if not isinstance(skills_path, str):
        raise ConfigurationError("upstream.yml skills_path must name the upstream skills folder")
    root = _validate_relative_path(skills_path, label="skills_path")

    temporary = Path(tempfile.mkdtemp(prefix=".engineering-inventory-"))
    checkout = temporary / "upstream"
    env = _clean_git_env()
    try:
        _git_output(["init", "--quiet", str(checkout)], env=env)
        fetch_ref = candidate_commit or ref.removeprefix("origin/")
        _git_output(
            [
                "fetch",
                "--quiet",
                "--depth=1",
                "--filter=blob:none",
                "--no-tags",
                repository,
                fetch_ref,
            ],
            cwd=checkout,
            env=env,
        )
        candidate = _git_output(["rev-parse", "FETCH_HEAD^{commit}"], cwd=checkout, env=env)
        if candidate_commit is not None and candidate != candidate_commit:
            raise QualificationError("resolved candidate differs from requested release commit")
        upstream_names = set(
            _git_output(
                ["ls-tree", "-d", "--name-only", f"{candidate}:{root}"],
                cwd=checkout,
                env=env,
            ).splitlines()
        )
        upstream_names = {
            name
            for name in upstream_names
            if name
            and subprocess.run(
                [
                    "git",
                    "cat-file",
                    "-e",
                    f"{candidate}:{root}/{name}/SKILL.md",
                ],
                cwd=checkout,
                env=env,
                check=False,
                capture_output=True,
                timeout=30,
            ).returncode
            == 0
        }
    finally:
        shutil.rmtree(temporary)

    config = copy.deepcopy(config)
    config["directories"] = [
        directory
        for directory in config["directories"]
        if not any(
            PurePosixPath(content.get("newRootPath", "")).name in exclusions
            for content in directory["contents"]
        )
    ]
    configured: dict[str, str] = {}
    template: dict | None = None
    for directory in config["directories"]:
        destination = PurePosixPath(directory["path"])
        if len(destination.parts) != 2 or destination.parts[0] != "skills":
            continue
        for content in directory["contents"]:
            source = PurePosixPath(content.get("newRootPath", ""))
            if source.parent != root:
                continue
            configured[source.name] = destination.name
            if source.name == destination.name and template is None:
                template = directory

    missing = sorted(set(configured) - upstream_names)
    if missing:
        raise BreakingDriftError(
            "removed or renamed configured upstream leaf(s) "
            f"{', '.join(missing)} at candidate {candidate}"
        )
    collisions = sorted(upstream_names & set(owned) - set(configured))
    if collisions:
        raise BreakingDriftError(
            "upstream leaf collides with repository-owned skill(s) "
            f"{', '.join(collisions)} at candidate {candidate}"
        )
    additions = sorted(upstream_names - set(configured) - set(owned) - set(exclusions))
    if additions and template is None:
        raise ConfigurationError(f"no ordinary leaf under {root} available as inventory template")

    committed = copy.deepcopy(config)
    for name in additions:
        directory = copy.deepcopy(template)
        directory["path"] = f"skills/{name}"
        content = directory["contents"][0]
        content["newRootPath"] = f"{root}/{name}"
        content["includePaths"] = [f"{root}/{name}/**/*"]
        committed["directories"].append(directory)
    committed["directories"].sort(
        key=lambda item: (
            not str(item["path"]).startswith("skills/"),
            str(item["path"]),
        )
    )

    pinned = copy.deepcopy(committed)
    for directory in pinned["directories"]:
        for content in directory["contents"]:
            if isinstance(content.get("git"), dict):
                content["git"]["ref"] = candidate
    (stage / VENDIR_MANIFEST).write_text(yaml.safe_dump(pinned, sort_keys=False))
    return committed, candidate


def _source_mappings(
    config: dict, source_commit: str, inventory: tuple[str, ...]
) -> tuple[SourceMapping, ...]:
    mappings: list[SourceMapping] = []
    for directory in config["directories"]:
        destination = PurePosixPath(directory["path"])
        if len(destination.parts) != 2 or destination.parts[0] != "skills":
            continue
        git_contents = [content for content in directory["contents"] if "git" in content]
        if len(git_contents) != 1:
            raise QualificationError(
                f"source mapping for {destination.as_posix()} must have exactly one Git source"
            )
        content = git_contents[0]
        git = content.get("git")
        repository = git.get("url") if isinstance(git, dict) else None
        source = content.get("newRootPath")
        if not isinstance(repository, str) or not repository:
            raise QualificationError(
                f"source mapping for {destination.as_posix()} has no repository URL"
            )
        if not isinstance(source, str) or not source:
            raise QualificationError(
                f"source mapping for {destination.as_posix()} has no source path"
            )
        source_path = _validate_relative_path(source, label="source mapping path")
        mappings.append(
            SourceMapping(
                source_repository=repository,
                source_commit=source_commit,
                source_path=source_path.as_posix(),
                destination_path=destination.as_posix(),
            )
        )

    destinations = [item.destination_path for item in mappings]
    sources = [(item.source_repository, item.source_path) for item in mappings]
    expected = {f"skills/{name}" for name in inventory}
    if len(destinations) != len(set(destinations)) or set(destinations) != expected:
        raise QualificationError(
            "source mapping destinations must match the imported skill inventory"
        )
    if len(sources) != len(set(sources)):
        raise QualificationError("source mapping source paths must be unique")
    return tuple(sorted(mappings, key=lambda item: item.destination_path))


def _owned_skills(package: Path, managed: tuple[str, ...]) -> tuple[str, ...]:
    skills = package / "skills"
    return tuple(
        sorted(
            path.name
            for path in skills.iterdir()
            if path.is_dir() and path.name not in managed and (path / "SKILL.md").is_file()
        )
    )


def _inventory(stage: Path, managed: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(name for name in managed if (stage / "skills" / name / "SKILL.md").is_file())


def _timeout(default: int = 120) -> int:
    """Seconds an upstream fetch, a vendir sync or the staged package tests may take:
    ``QUALIFY_TIMEOUT``, else ``default``. Their time follows the host's load, so a loaded host
    raises it rather than failing on a fixed limit."""
    raw = os.environ.get(TIMEOUT_VARIABLE, str(default))
    if not raw.isdigit() or int(raw) == 0:
        raise ConfigurationError(
            f"{TIMEOUT_VARIABLE} must be a whole number of seconds, not {raw!r}"
        )
    return int(raw)


def _timed_out(what: str, timeout: int) -> QualificationTimeoutError:
    return QualificationTimeoutError(
        f"{what} timed out after {timeout} seconds; on a loaded host raise {TIMEOUT_VARIABLE}"
    )


def _mirror_sources(config: dict, root: Path, timeout: int) -> None:
    """Point every Git source of ``config`` at a local bare clone in ``root``, made once per URL, so
    vendir's clone per directory (one per imported skill) reads the disk, not the network."""
    clean_env = _clean_git_env()
    mirrors: dict[str, str] = {}
    for directory in config["directories"]:
        for content in directory["contents"]:
            if not isinstance((git := content.get("git")), dict):
                continue
            url = git["url"]
            if url not in mirrors:
                mirror = root / f"{len(mirrors)}.git"
                try:
                    subprocess.run(
                        ["git", "clone", "--quiet", "--bare", url, str(mirror)],
                        env=clean_env,
                        check=True,
                        capture_output=True,
                        timeout=timeout,
                    )
                except subprocess.TimeoutExpired as error:
                    raise _timed_out(f"fetching {url}", timeout) from error
                except (OSError, subprocess.SubprocessError) as error:
                    raise QualificationError(f"fetching {url} failed: {error}") from error
                mirrors[url] = str(mirror)
            # A copy, since the manifest's YAML aliases share one mapping between directories.
            content["git"] = {**git, "url": mirrors[url]}


def _sync_manifest(stage: Path, mode: Literal["update", "locked"]) -> None:
    timeout = _timeout()
    manifest = stage / VENDIR_MANIFEST
    original = manifest.read_text()
    config = yaml.safe_load(original)
    mirrors = Path(tempfile.mkdtemp(prefix=".vendir-upstream-"))
    env = _clean_git_env()
    command = ["vendir", "sync"]
    if mode == "locked":
        command.append("--locked")
    command.extend(["--chdir", str(stage)])
    try:
        _mirror_sources(config, mirrors, timeout)
        manifest.write_text(yaml.safe_dump(config, sort_keys=False))
        subprocess.run(command, env=env, check=True, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        raise _timed_out("vendir sync", timeout) from error
    except (OSError, subprocess.SubprocessError) as error:
        raise QualificationError(f"vendir sync failed for {VENDIR_MANIFEST}: {error}") from error
    finally:
        # The lock names no URL, so only the manifest carries the mirror and gets its own text back.
        manifest.write_text(original)
        shutil.rmtree(mirrors, ignore_errors=True)


def _owned_manifest(package: Path, owned: tuple[str, ...]) -> tuple[FileHash, ...]:
    paths = [
        path
        for name in owned
        if (package / "skills" / name).exists()
        for path in _manifest_files(package / "skills" / name)
    ]
    return hash_files(package, paths)


def _patch_manifest(stage: Path) -> tuple[FileHash, ...]:
    series = stage / "patches" / "series"
    if not series.exists():
        return ()
    patches = []
    try:
        lines = series.read_text().splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise QualificationError("unreadable patch series: patches/series") from error
    for line in lines:
        value = line.strip()
        if value and not value.startswith("#"):
            relative = _validate_relative_path(value, label="patch series path")
            patch = stage.joinpath(*relative.parts)
            if not patch.is_file():
                raise QualificationError(f"missing patch file: {value}")
            patches.append(patch)
    try:
        return hash_files(stage, patches)
    except OSError as error:
        path = Path(error.filename) if error.filename else None
        label = path.relative_to(stage).as_posix() if path and _is_below(path, stage) else "unknown"
        raise QualificationError(f"unreadable patch file: {label}") from error


def _license_manifest(
    stage: Path, previous: Provenance | None, configs: tuple[dict, ...] | None = None
) -> tuple[FileHash, ...]:
    if previous:
        missing = [
            item.path for item in previous.license_files if not (stage / item.path).is_file()
        ]
        if missing:
            raise QualificationError(f"missing legal file: {', '.join(missing)}")
    licenses = stage / "LICENSES"
    manifest = hash_files(stage, _manifest_files(licenses)) if licenses.exists() else ()
    legal_required = bool(configs) and any(
        content.get("legalPaths")
        for config in configs
        for directory in config["directories"]
        for content in directory.get("contents", [])
    )
    if legal_required and not manifest:
        raise QualificationError("missing legal file declared by vendir configuration")
    return manifest


def _output_manifest(stage: Path, inventory: tuple[str, ...]) -> tuple[FileHash, ...]:
    paths = [path for name in inventory for path in _manifest_files(stage / "skills" / name)]
    return hash_files(stage, paths)


def _changed_skills(previous: Provenance | None, proposed: Provenance) -> tuple[str, ...]:
    if not previous:
        return ()
    old = {item.path: (item.sha256, item.mode) for item in previous.output_files}
    new = {item.path: (item.sha256, item.mode) for item in proposed.output_files}
    names = {
        PurePosixPath(path).parts[1]
        for path in old.keys() | new.keys()
        if old.get(path) != new.get(path) and len(PurePosixPath(path).parts) > 2
    }
    return tuple(sorted(names))


def _setup_contract_changed(previous: Provenance | None, proposed: Provenance) -> bool:
    if previous is None:
        return False
    prefix = "skills/setup-engineering-workflow-for-apm/"
    old = tuple(item for item in previous.output_files if item.path.startswith(prefix))
    new = tuple(item for item in proposed.output_files if item.path.startswith(prefix))
    return old != new


def _validate_locked_reproduction(package: Path, proposed: Provenance) -> None:
    actual = _output_manifest(package, proposed.included_skills)
    if actual != proposed.output_files:
        raise QualificationError("locked reproduction differs from committed imported files")
    actual_licenses = _license_manifest(package, None)
    if actual_licenses != proposed.license_files:
        raise QualificationError("locked reproduction differs from committed legal files")


LOCKED_TEST_COMMAND = "python -m pytest -q -m 'not live_agent' tests"
LOCKED_TEST_SKIPPED = (
    "NOT RUN (locked: the stage matches the committed package, which mise run test covers)"
)


def _run_package_tests(stage: Path) -> tuple[str, str]:
    tests = stage / "tests"
    command_text = LOCKED_TEST_COMMAND
    if not tests.is_dir():
        return command_text, "NOT RUN (no package tests)"
    env = os.environ.copy()
    env["CAPABILITY_PACK_QUALIFICATION_STAGE_ROOT"] = str(stage.resolve())
    timeout = _timeout(300)
    try:
        subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-m", "not live_agent", "tests"],
            cwd=stage,
            env=env,
            check=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        raise _timed_out("non-live package tests", timeout) from error
    except (OSError, subprocess.SubprocessError) as error:
        raise QualificationError(f"non-live package tests failed: {error}") from error
    return command_text, "PASS"


def _sibling_dependencies(package: Path) -> list[Path]:
    """The packages beside `package` that its apm.yml pulls in by git (`<owner>/<repo>/<name>`), and theirs."""
    found: list[Path] = []
    path = package / "apm.yml"
    manifest = (yaml.safe_load(path.read_text()) if path.is_file() else None) or {}
    for item in (manifest.get("dependencies") or {}).get("apm") or []:
        name = str(item.get("git", "")).rsplit("/", 1)[-1] if isinstance(item, dict) else ""
        if name and (sibling := package.parent / name).joinpath("apm.yml").is_file():
            found += [sibling, *_sibling_dependencies(sibling)]
    return list(dict.fromkeys(found))


def _replace_atomically(package: Path, staged: Path) -> None:
    backup = Path(tempfile.mkdtemp(prefix=f".{package.name}-backup-", dir=package.parent))
    backup.rmdir()
    package.rename(backup)
    try:
        staged.rename(package)
    except BaseException:
        backup.rename(package)
        raise
    shutil.rmtree(backup)


def qualify(
    package_root: Path,
    mode: Literal["update", "locked", "regenerate"],
    summary_path: Path | None = None,
    *,
    source_tag: str | None = None,
    candidate_commit: str | None = None,
) -> QualificationResult:
    package = package_root.resolve()
    if mode not in {"update", "locked", "regenerate"}:
        raise ValueError(f"unknown qualification mode: {mode}")
    if not package.is_dir():
        raise ConfigurationError(f"package does not exist: {package}")
    if summary_path and _is_below(summary_path.resolve(strict=False), package):
        raise ConfigurationError("summary path must be outside the package root")
    config = _load_manifest(package / VENDIR_MANIFEST)
    policy = _load_upstream_policy(package)
    _ledger_decisions(package)
    if mode == "locked":
        _validate_overlay_reproduction(package, policy)
    _validate_source_policy(package, config, policy)
    _source_commit(package)
    original_managed = _managed_skills(config)
    overlay_names = tuple(destination.name for _, destination in _overlay_entries(package, policy))
    try:
        previous = load_provenance(package / "provenance.yml")
    except FileNotFoundError:
        previous = None
    except (KeyError, TypeError, ValueError, yaml.YAMLError) as error:
        raise QualificationError(f"invalid provenance: {error}") from error
    # An imported skill whose vendir entry and overlay are both gone was retired by the
    # maintainer: its leaf is pruned, where a configured leaf that vanishes is drift.
    retired = tuple(
        sorted(
            set(previous.included_skills if previous else ())
            - set(original_managed)
            - set(overlay_names)
        )
    )
    owned = _owned_skills(
        package, tuple(sorted(set(original_managed) | set(overlay_names) | set(retired)))
    )
    declared_owned = tuple(sorted(policy.get("owned_skills", ())))
    if policy and owned != declared_owned:
        undeclared = sorted(set(owned) - set(declared_owned))
        missing = sorted(set(declared_owned) - set(owned))
        details = []
        if undeclared:
            details.append(f"undeclared: {', '.join(undeclared)}")
        if missing:
            details.append(f"missing: {', '.join(missing)}")
        raise ConfigurationError(
            f"{package.name} repository-owned skill policy violated: " + "; ".join(details)
        )
    original_owned = _owned_manifest(package, owned)

    temporary = Path(tempfile.mkdtemp(prefix=f".{package.name}-stage-", dir=package.parent))
    staged = temporary / package.name
    try:
        shutil.copytree(package, staged, symlinks=True)
        # the sibling packages it depends on go beside it, as a release tag holds them, so its tests find them
        for sibling in _sibling_dependencies(package):
            shutil.copytree(sibling, temporary / sibling.name, symlinks=True)
        for name in retired:
            shutil.rmtree(staged / "skills" / name, ignore_errors=True)
        committed_config = config
        if mode == "update":
            committed_config, _ = _reconcile_inventory(
                staged,
                config,
                owned,
                candidate_commit,
                tuple(policy.get("exclusions", [])),
                policy.get("skills_path"),
            )
        managed = _managed_skills(committed_config)
        # regenerate writes like update but syncs the lock's commit, so an overlay edit stays local.
        _sync_manifest(staged, "update" if mode == "update" else "locked")
        if mode == "update":
            (staged / VENDIR_MANIFEST).write_text(yaml.safe_dump(committed_config, sort_keys=False))
        _validate_symlinks(staged)
        overlay_files = _overlay_hashes(package, policy)
        if (
            mode == "update"
            and candidate_commit is not None
            and previous
            and previous.owned_overlays
            and previous.owned_overlays != overlay_files
        ):
            raise QualificationError(
                "owned overlay changed during upstream intake; review it separately"
            )
        if _owned_manifest(staged, owned) != original_owned:
            raise QualificationError("vendir changed a repository-owned skill")
        inventory = _inventory(staged, managed)
        source_files = _output_manifest(staged, inventory)
        removed = tuple(
            sorted(
                set(previous.included_skills if previous else ())
                - set(inventory)
                - (set(overlay_names) - set(managed))
                - set(retired)
            )
        )
        if removed:
            old_commit = previous.source_commit if previous else "unknown"
            raise BreakingDriftError(
                f"removed or renamed imported skill(s) {', '.join(removed)} from {old_commit}"
            )
        source_commit = _source_commit(staged)
        source_mappings = _source_mappings(committed_config, source_commit, inventory)
        license_files = _license_manifest(staged, previous, (committed_config,))
        if mode != "locked" and previous and previous.license_files != license_files:
            raise LicenseDriftError("upstream license files changed; explicit review is required")
        tuned = tuple(sorted(set(overlay_names) & set(managed)))
        if mode != "locked" and previous:
            _require_ported(package, previous, source_files, source_commit, tuned, source_mappings)
        patch_files: tuple[FileHash, ...] = ()
        try:
            patch_files = _patch_manifest(staged)
            _apply_substitutions(staged, inventory, _substitution_rules(policy))
            _apply_patches(staged, package.parent)
            _apply_overlays(staged, package, policy)
        except QualificationError as error:
            if summary_path:
                partial = Provenance(
                    source_commit=source_commit,
                    source_tag=source_tag or (previous.source_tag if previous else None),
                    stable_baseline_tag=(
                        source_tag or (previous.stable_baseline_tag if previous else None)
                    ),
                    included_skills=inventory,
                    excluded_skills=tuple(
                        sorted(
                            set(_excluded_skills(committed_config))
                            | set(policy.get("exclusions", []))
                        )
                    ),
                    owned_overlays=overlay_files,
                    source_mappings=source_mappings,
                    source_files=source_files,
                    patch_files=patch_files,
                    license_files=license_files,
                    output_files=(),
                )
                message = str(error)
                failure = (
                    message.split(":", 2)[1].strip()
                    if message.startswith("patch failed:")
                    else message
                )
                summary_path.write_text(
                    render_summary(
                        previous,
                        partial,
                        changed_skills=(),
                        patch_failures=(failure,),
                        test_command="python -m pytest -q -m 'not live_agent' tests",
                        test_result="NOT RUN",
                        setup_contract_changed=False,
                        transitioned_to_owned=overlay_names,
                    )
                )
            raise
        proposed = Provenance(
            source_commit=source_commit,
            source_tag=source_tag or (previous.source_tag if previous else None),
            stable_baseline_tag=(
                source_tag or (previous.stable_baseline_tag if previous else None)
            ),
            included_skills=inventory,
            excluded_skills=tuple(
                sorted(set(_excluded_skills(committed_config)) | set(policy.get("exclusions", [])))
            ),
            owned_overlays=overlay_files,
            source_mappings=source_mappings,
            source_files=source_files,
            patch_files=patch_files,
            license_files=license_files,
            output_files=_output_manifest(staged, inventory),
        )
        added = tuple(sorted(set(inventory) - set(previous.included_skills if previous else ())))
        changed_skills = tuple(
            name
            for name in _changed_skills(previous, proposed)
            if name not in set(overlay_names) - set(tuned)
        )
        write_provenance(staged / "provenance.yml", proposed)
        proposed_version = None
        content_changed = bool(
            previous
            and (previous.source_commit != proposed.source_commit or added or changed_skills)
        )
        has_versioned_metadata = (staged / "apm.yml").exists() or (
            staged / ".claude-plugin" / "plugin.json"
        ).exists()
        # A regenerate ships an overlay edit at the lock: the lockstep release sets every package's version (#3156),
        # so a bump here would move one package alone and leave its sibling `ref:` pins behind.
        if mode == "update" and content_changed and has_versioned_metadata:
            proposed_version = _update_package_version(
                staged,
                _version_magnitude(previous, source_tag, (*added, *retired)),
                _released_version(package),
            )
        if mode == "locked":
            # An identical stage is the pass condition, so validate it first: the staged
            # tests would run the files `mise run test` runs from the checkout.
            _validate_locked_reproduction(package, proposed)
            if previous and previous != proposed:
                raise QualificationError("locked reproduction differs from committed provenance")
            test_command = LOCKED_TEST_COMMAND
            test_result = LOCKED_TEST_SKIPPED
        else:
            test_command, test_result = _run_package_tests(staged)
        summary = render_summary(
            previous,
            proposed,
            changed_skills=changed_skills,
            patch_failures=(),
            test_command=test_command,
            test_result=test_result,
            setup_contract_changed=(
                "setup-engineering-workflow-for-apm" not in overlay_names
                and _setup_contract_changed(previous, proposed)
            ),
            transitioned_to_owned=overlay_names,
            retired=retired,
        )
        if mode != "locked":
            if summary_path:
                summary_path.write_text(summary)
            _replace_atomically(package, staged)
            changed = previous != proposed
        else:
            if summary_path:
                summary_path.write_text(summary)
            changed = False
        return QualificationResult(
            changed=changed,
            source_commit=source_commit,
            added_skills=added,
            removed_skills=retired,
            summary=summary,
            proposed_version=proposed_version,
            changed_skills=changed_skills,
        )
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)


SMOKE_REPOSITORY = "RELEASE_SMOKE_REPOSITORY"
SMOKE_WORKFLOW = "RELEASE_SMOKE_WORKFLOW"


def run_smoke(
    head: str,
    environment: Mapping[str, str] | None = None,
    runner: Callable[[list[str]], str] | None = None,
    sleep: Callable[[float], None] | None = None,
    attempts: int = 60,
) -> tuple[str, str]:
    """On demand, never a release gate: dispatch the `workflow_dispatch` smoke workflow of the private organization
    repository the caller's own configuration names, for `head`, wait for it, and return (run URL, conclusion).
    The repository (owner/name) and the workflow file come from RELEASE_SMOKE_REPOSITORY and RELEASE_SMOKE_WORKFLOW,
    never from this repository; RELEASE_SMOKE_PR, when set, is the workflow's pr input. The workflow names its runs
    after the ref it checked (`run-name`), so a run's title holds the head it ran for."""
    environment = os.environ if environment is None else environment
    repository, workflow = environment.get(SMOKE_REPOSITORY), environment.get(SMOKE_WORKFLOW)
    if not repository or not workflow:
        raise ConfigurationError(
            f"smoke run: set {SMOKE_REPOSITORY} (owner/name of a private organization repository) and "
            f"{SMOKE_WORKFLOW} (its workflow_dispatch workflow file)"
        )
    if not re.fullmatch(r"[0-9a-f]{40}", head):
        raise ConfigurationError(f"smoke run: not a full commit sha: {head}")

    def gh(arguments: list[str]) -> str:
        try:
            return subprocess.run(
                ["gh", *arguments], check=True, text=True, capture_output=True, timeout=3600
            ).stdout
        except (OSError, subprocess.SubprocessError) as error:
            raise ConfigurationError(f"smoke run: gh failed: {error}") from error

    run = runner or gh
    wait = sleep or time.sleep
    listing = [
        "run", "list", "--repo", repository, "--workflow", workflow, "--event", "workflow_dispatch",
        "--limit", "100", "--json", "databaseId,displayTitle",
    ]  # fmt: skip

    def known() -> set[int]:
        return {
            item["databaseId"]
            for item in json.loads(run(listing))
            if head in (item.get("displayTitle") or "")
        }

    before = known()
    inputs = ["-f", f"ref={head}"]
    if environment.get("RELEASE_SMOKE_PR"):
        inputs += ["-f", f"pr={environment['RELEASE_SMOKE_PR']}"]
    dispatched = run(["workflow", "run", workflow, "--repo", repository, *inputs])
    # gh prints the new run's URL when it dispatches: that is this call's own run, whatever else started meanwhile
    own = re.search(r"/actions/runs/(\d+)", dispatched or "")
    identifier = int(own.group(1)) if own else None
    for _ in range(0 if identifier else attempts):
        started = known() - before
        if started:
            identifier = max(started)
            break
        wait(10)
    if identifier is None:
        raise ConfigurationError(f"smoke run: the {workflow} run for {head} never started")
    view = ["run", "view", str(identifier), "--repo", repository, "--json", "conclusion,url,status"]
    try:
        run(["run", "watch", str(identifier), "--repo", repository, "--exit-status"])
    except ConfigurationError:
        pass  # a failed run exits non-zero; its conclusion is read below
    result = json.loads(run(view))
    if result.get("status") != "completed":
        # the watch itself broke (a network or permission error): the run has no result yet, so report none
        raise ConfigurationError(
            f"smoke run: {result.get('url')} has not finished ({result.get('status')})"
        )
    return str(result["url"]), str(result.get("conclusion"))
