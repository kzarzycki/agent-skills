"""Cut a lockstep release of all capability-pack packages when any package has pending `changelog.d/` entries, and
check a tree is exactly that cut.

`cut_release` computes one unified version across the repository, bumps every package manifest to that version and
pins each internal sibling at the literal tag of the same release (`ref: <sibling>-vX.Y.Z-dev`), folds each package's `changelog.d/` entries (or a lockstep no-changes note for
untouched packages) into its `CHANGELOG.md`; it writes files only, and committing, pushing, tagging and the PR are
the caller's (the release workflow, or a person). `verify_release` reruns that fold on a base tree and requires the
head tree to be identical, which is what lets a release PR skip the verifier: nothing in it is a hand edit (#1861,
#3156).
"""

from __future__ import annotations

import datetime
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
import textwrap
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml

from tools.capability_pack.qualify import (
    ConfigurationError,
    QualificationError,
    _next_version,
    _semver,
    released_package_of,
)

MAGNITUDES = ("patch", "minor")
OWNER_REPO = "kzarzycki/agent-skills"
# The suffix of the tag every release puts on its commit (release.yml's `tag` job); a stable tag is a later promotion
# of that same commit, so a sibling pinned at its `-dev` tag pulls the same files on both lines (#2678, #2767).
DEV_SUFFIX = "-dev"
INSTALL_TIMEOUT = 900
LOCKSTEP_NO_CHANGES = "- No changes in this package; bumped in lockstep."
_HEADING = re.compile(r"^## ", re.MULTILINE)
_APM_VERSION = re.compile(r"^(version:[ \t]*['\"]?)([^'\"\s#]+)", re.MULTILINE)
_PLUGIN_VERSION = re.compile(r'("version"[ \t]*:[ \t]*")([^"]*)(")')


@dataclass(frozen=True)
class Release:
    package: str
    version: str
    section: str  # the CHANGELOG section as it reads after the fold
    entries: tuple[str, ...]  # the issue numbers folded, in order


def packages(root: Path) -> list[Path]:
    """The released packages: top-level directories with `changelog.d/` and `apm.yml`. A Claude Code plugin manifest is optional: an APM-only
    package (`engineering-hooks`) has none, and its `apm.yml` alone carries the version."""
    return sorted(
        path
        for path in root.iterdir()
        if (path / "changelog.d").is_dir() and (path / "apm.yml").is_file()
    )


def latest_released_version(repository: Path) -> str | None:
    """The highest `<package>-vX.Y.Z` (or `-dev`, or its old name `-next`) tag across all packages in `repository`'s local tags."""
    result = subprocess.run(
        ["git", "tag", "--list", "*-v*"],
        cwd=repository,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if result.returncode != 0:
        raise ConfigurationError(f"git tag --list failed: {result.stderr.strip()}")
    newest: tuple[int, int, int] | None = None
    for tag in result.stdout.split():
        match = re.fullmatch(r"(.+)-v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-dev|-next)?", tag)
        if match:
            version = (int(match.group(2)), int(match.group(3)), int(match.group(4)))
            if newest is None or version > newest:
                newest = version
    return ".".join(map(str, newest)) if newest is not None else None


def check_entry_names(package: Path) -> list[Path]:
    """The package's `changelog.d/` entries, refusing any not named `<issue>.md`: the one rule the cut and the PR
    check (`changelog-check`) share, so a misnamed entry fails its PR instead of the next cut (#2713)."""
    files = [path for path in (package / "changelog.d").glob("*.md") if path.name != "README.md"]
    named = sorted(path.name for path in files if not path.stem.isdigit())
    if named:
        raise ConfigurationError(
            f"{package.name}/changelog.d entries must be named <issue>.md: {', '.join(named)}"
        )
    return files


def _entries(package: Path) -> list[Path]:
    return sorted(check_entry_names(package), key=lambda path: int(path.stem))


def check_changelog_names(root: Path) -> None:
    """Every released package's entries are named `<issue>.md`, or ConfigurationError for the first that is not."""
    for package in packages(root.resolve()):
        check_entry_names(package)


def _current_version(package: Path) -> str:
    match = _APM_VERSION.search((package / "apm.yml").read_text())
    manifest = package / ".claude-plugin" / "plugin.json"
    plugin = json.loads(manifest.read_text()) if manifest.is_file() else None
    if not match or (plugin is not None and match.group(2) != plugin.get("version")):
        raise ConfigurationError(f"{package.name}: apm.yml and plugin.json versions disagree")
    _semver(match.group(2))
    return match.group(2)


def _unified_current_version(pkgs: Sequence[Path]) -> str:
    """The highest current manifest version across all released packages."""
    versions = [_current_version(package) for package in pkgs]
    return max(versions, key=_semver)


def next_version(current: str, released: str | None, magnitude: str) -> str:
    """The lockstep release version: the highest released tag moved by `magnitude`, or the highest manifest version
    when an update or baseline bump already moved it further, or the manifest version when nothing was ever tagged."""
    if magnitude not in MAGNITUDES:
        raise ConfigurationError(f"magnitude must be one of {', '.join(MAGNITUDES)}: {magnitude}")
    if released is None:
        return current
    proposed = _next_version(released, magnitude)
    return current if _semver(current) > _semver(proposed) else proposed


_ADOPT = re.compile(r"^adopt:[ \t]*", re.MULTILINE)
ADOPT_HEADING = "### Adopt in projects"


def split_adopt(entry: str) -> tuple[str, str | None]:
    """An entry's changelog bullet and its optional adopt item: the text from a line starting `adopt:` to the
    end of the file is what a consumer changes (the file and the exact edit), kept out of the bullet (#1631)."""
    match = _ADOPT.search(entry)
    if not match:
        return entry.strip(), None
    item = entry[match.end() :].strip()
    return entry[: match.start()].strip(), item or None


def _adopt_section(items: list[str]) -> str:
    lines = []
    for item in items:
        first, _, rest = item.partition("\n")
        lines.append(f"- {first.strip()}")
        lines += [
            f"  {line}" if line.strip() else "" for line in textwrap.dedent(rest).splitlines()
        ]
    return f"{ADOPT_HEADING}\n\n" + "\n".join(lines)


def _fold(
    changelog: str, version: str, bullets: str, date: str, adopt: list[str] | None = None
) -> tuple[str, str]:
    """The new CHANGELOG text and the version's section in it: the entries go under `## <version> - <date>` after
    `## Unreleased`, or extend an existing `## <version>` heading."""
    existing = re.search(rf"^## {re.escape(version)}(?: - .*)?$", changelog, re.MULTILINE)
    if existing:
        following = _HEADING.search(changelog, existing.end())
        end = following.start() if following else len(changelog)
        current = changelog[existing.start() : end].rstrip()
        heading = re.search(rf"^{re.escape(ADOPT_HEADING)}$", current, re.MULTILINE)
        if heading:  # plain bullets stay above the adoption list; new items join it
            head, tail = current[: heading.start()].rstrip(), current[heading.start() :].rstrip()
            extra = "\n" + "\n".join(_adopt_section(adopt).splitlines()[2:]) if adopt else ""
            section = f"{head}\n{bullets}\n\n{tail}{extra}\n"
        else:
            section = f"{current}\n{bullets}\n" + (f"\n{_adopt_section(adopt)}\n" if adopt else "")
        start = existing.start()
    else:
        unreleased = re.search(r"^## Unreleased$", changelog, re.MULTILINE)
        following = _HEADING.search(changelog, unreleased.end() if unreleased else 0)
        start = end = following.start() if following else len(changelog)
        section = f"## {version} - {date}\n\n{bullets}\n" + (
            f"\n{_adopt_section(adopt)}\n" if adopt else ""
        )
    before = changelog[:start].rstrip("\n")
    after = changelog[end:].lstrip("\n")
    return f"{before}\n\n{section}" + (f"\n{after}" if after else ""), section


def _set_ref(text: str, package: str, new: str) -> str:
    """Point a `ref: ^<semver>` that follows this package's `git:` line at `^<new>`."""
    pattern = re.compile(
        rf"(git:[ \t]*{re.escape(OWNER_REPO)}/{re.escape(package)}[ \t]*\n[ \t]*(?:-[ \t]+)?ref:[ \t]*)"
        rf"\^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\b"
    )
    return pattern.sub(rf"\g<1>^{new}", text)


def sibling_tag(sibling: str, version: str) -> str:
    """The tag a release of `version` puts on `sibling`, which every other package pins it at."""
    return f"{sibling}-v{version}{DEV_SUFFIX}"


def _set_sibling_ref(text: str, sibling: str, version: str) -> str:
    """Point the `ref:` that follows this sibling's `git:` line at its literal tag of `version`. apm matches no `^`
    range to a prerelease tag, so a range would leave a package pinned alone uninstallable while only `-dev` tags
    exist (#2767); every package is released in lockstep on one commit, so an exact pin is the same files. Rewrites a
    range (the form before #2767) or a literal tag of any release line."""
    semver = r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
    pattern = re.compile(
        rf"(git:[ \t]*{re.escape(OWNER_REPO)}/{re.escape(sibling)}[ \t]*\n[ \t]*(?:-[ \t]+)?ref:[ \t]*)"
        rf"(?:\^{semver}|{re.escape(sibling)}-v{semver}(?:-dev|-next)?)(?=[ \t]*(?:#|$))",
        re.MULTILINE,
    )
    return pattern.sub(lambda match: match.group(1) + sibling_tag(sibling, version), text)


def write_version(package: Path, version: str, sibling_names: Collection[str] = ()) -> None:
    """Set `version` where a release sets it, changing only those lines: both manifests, internal sibling `ref:` pins
    in `apm.yml` (each the sibling's literal tag of `version`), and the `ref:` ranges of the package in its README and
    consumer fixture."""
    _current_version(package)
    apm = package / "apm.yml"
    apm_text = _APM_VERSION.sub(rf"\g<1>{version}", apm.read_text(), count=1)
    for sibling in sibling_names:
        apm_text = _set_sibling_ref(apm_text, sibling, version)
    apm.write_text(apm_text)
    plugin = package / ".claude-plugin" / "plugin.json"
    if plugin.is_file():
        plugin.write_text(_PLUGIN_VERSION.sub(rf"\g<1>{version}\g<3>", plugin.read_text(), count=1))
    for path in (package / "README.md", package / "tests" / "consumer" / "apm.yml"):
        if path.is_file():
            text = path.read_text()
            changed = _set_ref(text, package.name, version)
            if changed != text:
                path.write_text(changed)


def cut_package(
    package: Path,
    version: str,
    date: str,
    *,
    sibling_names: Collection[str] = (),
    dry_run: bool = False,
) -> Release:
    entries = _entries(package)
    parts = [split_adopt(path.read_text()) for path in entries]
    bullets = "\n".join(bullet for bullet, _ in parts) if entries else LOCKSTEP_NO_CHANGES
    adopt = [item for _, item in parts if item]
    changelog = package / "CHANGELOG.md"
    text, section = _fold(changelog.read_text(), version, bullets, date, adopt)
    if not dry_run:
        write_version(package, version, sibling_names)
        changelog.write_text(text)
        for path in entries:
            path.unlink()
    return Release(package.name, version, section, tuple(path.stem for path in entries))


def cut_release(
    root: Path,
    *,
    magnitude: str = "patch",
    released: str | None = None,
    version: str | None = None,
    dates: Mapping[str, str] | None = None,
    today: datetime.date | None = None,
    dry_run: bool = False,
) -> list[Release]:
    """Cut a lockstep release of every package under `root` whenever at least one package has pending entries.
    `released` overrides the highest tagged version (default: `root`'s git tags); `version` and `dates` pin the
    unified version or per-package heading dates."""
    root = root.resolve()
    pkgs = packages(root)
    if not pkgs:
        raise ConfigurationError("nothing to release: no packages found")
    # validate every package's changelog.d entry names before checking whether any are pending
    pending = [bool(_entries(package)) for package in pkgs]
    if not any(pending):
        raise ConfigurationError("nothing to release: no package's changelog.d holds an entry")
    latest = latest_released_version(root) if released is None else released
    current = _unified_current_version(pkgs)
    target = version or next_version(current, latest, magnitude)
    if latest is not None and _semver(target) <= _semver(latest):
        raise ConfigurationError(f"v{target} is not after the last release v{latest}")
    sibling_names = tuple(package.name for package in pkgs)
    date = (today or datetime.datetime.now(datetime.UTC).date()).isoformat()
    return [
        cut_package(
            package,
            target,
            (dates or {}).get(package.name, date),
            sibling_names=sibling_names,
            dry_run=dry_run,
        )
        for package in pkgs
    ]


def _export(repository: Path, commit: str, destination: Path) -> None:
    """Write `commit`'s tracked tree to `destination` (no checkout, no write under .git)."""
    with tempfile.TemporaryFile() as archive:
        subprocess.run(
            ["git", "archive", "--format=tar", commit],
            cwd=repository,
            check=True,
            stdout=archive,
            timeout=300,
        )
        archive.seek(0)
        with tarfile.open(fileobj=archive) as tar:
            tar.extractall(destination, filter="tar")


def _tree(root: Path) -> dict[str, tuple[bytes, bool]]:
    return {
        path.relative_to(root).as_posix(): (
            path.read_bytes() if not path.is_symlink() else str(path.readlink()).encode(),
            bool(path.lstat().st_mode & 0o111),
        )
        for path in root.rglob("*")
        if path.is_file() or path.is_symlink()
    }


def _head_dates(head: Path, releases: Mapping[str, str]) -> dict[str, str]:
    dates = {}
    for name, version in releases.items():
        changelog = head / name / "CHANGELOG.md"
        text = changelog.read_text() if changelog.is_file() else ""
        match = re.search(
            rf"^## {re.escape(version)} - (\d{{4}}-\d{{2}}-\d{{2}})$", text, re.MULTILINE
        )
        if match:
            datetime.date.fromisoformat(match.group(1))
            dates[name] = match.group(1)
    return dates


def verify_release(
    repository: Path, base: str, head: str = "HEAD", released: str | None = None
) -> list[Release]:
    """Refuse unless `head`'s tree is exactly the lockstep release cut of `base` (their merge base): every package
    at the unified next patch or minor (or the further baseline version), each heading dated as `head` dates it, and
    no other change. Returns the releases it reproduced."""
    repository = repository.resolve()
    latest = latest_released_version(repository) if released is None else released
    merge_base = subprocess.run(
        ["git", "merge-base", base, head],
        cwd=repository,
        check=True,
        text=True,
        capture_output=True,
        timeout=60,
    ).stdout.strip()
    work = Path(tempfile.mkdtemp(prefix="release-verify-"))
    try:
        base_tree, head_tree = work / "base", work / "head"
        _export(repository, merge_base, base_tree)
        _export(repository, head, head_tree)
        versions = {
            package.name: _current_version(head_tree / package.name)
            for package in packages(base_tree)
            if (head_tree / package.name / "apm.yml").is_file()
        }
        distinct = sorted(set(versions.values()))
        if len(distinct) > 1:
            detail = ", ".join(f"{name}={ver}" for name, ver in sorted(versions.items()))
            raise ConfigurationError(
                f"{head} is not a lockstep release cut: package versions disagree ({detail})"
            )
        dates = _head_dates(head_tree, versions)
        expected = _tree(head_tree)
        failures = []
        for magnitude in MAGNITUDES:
            attempt = work / magnitude
            shutil.copytree(base_tree, attempt, symlinks=True)
            releases = cut_release(attempt, magnitude=magnitude, released=latest, dates=dates)
            actual = _tree(attempt)
            if actual == expected:
                return releases
            differing = sorted(
                path
                for path in expected.keys() | actual.keys()
                if expected.get(path) != actual.get(path)
            )
            failures.append(f"{magnitude}: {', '.join(differing[:20])}")
        raise ConfigurationError(
            f"{head} is not the release cut of {merge_base}; files that differ from the cut: "
            + "; ".join(failures)
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)


def release_tags(repository: Path, commit: str = "HEAD") -> list[str]:
    """`<package>-v<version>` for every released package when `commit` is a release commit (changes any released
    package's plugin manifest, `apm.yml`, or `CHANGELOG.md`). Refuses if packages disagree on the lockstep version."""
    repository = repository.resolve()
    changed = subprocess.run(
        ["git", "diff-tree", "--root", "--no-commit-id", "--name-only", "-r", commit],
        cwd=repository,
        check=True,
        text=True,
        capture_output=True,
        timeout=60,
    ).stdout.split()
    touched = {
        name
        for path in changed
        if (name := released_package_of(repository, path))
        and (repository / name / "apm.yml").is_file()
    }
    if not touched:
        return []
    pkgs = packages(repository)
    versions = {package.name: _current_version(package) for package in pkgs}
    distinct = sorted(set(versions.values()))
    if len(distinct) != 1:
        detail = ", ".join(f"{name}={ver}" for name, ver in sorted(versions.items()))
        raise ConfigurationError(
            f"release commit is not in lockstep: package versions disagree ({detail})"
        )
    version = distinct[0]
    return [f"{package.name}-v{version}" for package in pkgs]


def install_alone(
    package: str, tag: str, *, apm: str = "apm", timeout: int = INSTALL_TIMEOUT
) -> None:
    """Install `package` at `tag`, and nothing else, into a scratch project with `apm` (the one mise pins), as a
    project that pins only it would; QualificationError when it doesn't install. Its sibling refs resolve on the
    forge, so the tags must be pushed first (#2767)."""
    manifest = {
        "name": "release-check",
        "version": "0.0.0",
        "targets": ["claude", "codex"],
        "dependencies": {"apm": [{"git": f"{OWNER_REPO}/{package}", "ref": tag}], "mcp": []},
    }
    with tempfile.TemporaryDirectory(prefix="release-install-") as scratch:
        project = Path(scratch)
        (project / "apm.yml").write_text(yaml.safe_dump(manifest, sort_keys=False))
        try:
            result = subprocess.run(
                [apm, "install"],
                cwd=project,
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout,
            )
        except FileNotFoundError as error:
            raise ConfigurationError(f"apm is required: run 'mise install' ({error})") from error
        except subprocess.TimeoutExpired as error:
            raise QualificationError(f"{tag}: apm install ran past {timeout} s") from error
    if result.returncode != 0:
        output = (result.stdout + result.stderr).strip().splitlines()
        tail = "\n".join(output[-40:])
        raise QualificationError(
            f"{tag} does not install alone (apm install exit {result.returncode}):\n{tail}"
        )
    print(f"{tag} installs alone: apm install exit 0")
