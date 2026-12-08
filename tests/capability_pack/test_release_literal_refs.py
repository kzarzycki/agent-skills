"""#2767: a release pins each sibling at the literal tag of the same release (`<sibling>-vX.Y.Z-dev`), never a `^`
range apm matches to no prerelease tag, and `release-check` installs each tagged package alone, as a project that
pins only it would."""

from __future__ import annotations

import datetime
import shutil
from pathlib import Path

import pytest
import yaml

from tools.capability_pack import cli
from tools.capability_pack.qualify import QualificationError
from tools.capability_pack.release import (
    OWNER_REPO,
    cut_release,
    install_alone,
    packages,
    sibling_tag,
)

REPOSITORY = Path(__file__).resolve().parents[2]
TODAY = datetime.date(2026, 12, 8)
# what a release reads and writes in a package; the rest of the tree plays no part in the cut
RELEASE_FILES = (
    "apm.yml",
    ".claude-plugin/plugin.json",
    "CHANGELOG.md",
    "README.md",
    "tests/consumer/apm.yml",
)


def sibling_refs(root: Path) -> dict[str, list[tuple[str, str]]]:
    """Each package's `(sibling, ref)` pairs: the dependencies its `apm.yml` names in this repository."""
    found = {}
    for package in packages(root):
        manifest = yaml.safe_load((package / "apm.yml").read_text())
        found[package.name] = [
            (str(item["git"]).removeprefix(f"{OWNER_REPO}/"), str(item["ref"]))
            for item in (manifest.get("dependencies") or {}).get("apm") or []
            if str(item.get("git", "")).startswith(f"{OWNER_REPO}/")
        ]
    return found


def assert_literal_refs(root: Path, version: str) -> None:
    """Every sibling ref in every package's `apm.yml` is the sibling's own tag of `version`, and none is a range."""
    refs = sibling_refs(root)
    assert any(refs.values()), "the fixture has no sibling dependency to check"
    wrong = [
        f"{package} -> {sibling}: {ref}"
        for package, pairs in refs.items()
        for sibling, ref in pairs
        if ref != f"{sibling}-v{version}-dev" or "^" in ref
    ]
    assert not wrong, wrong


def _package(repo: Path, name: str, ref: str | None, deps: tuple[str, ...] = ()) -> None:
    package = repo / name
    (package / ".claude-plugin").mkdir(parents=True)
    (package / "changelog.d").mkdir()
    items = "".join(
        f"  - git: {OWNER_REPO}/{dep}\n    ref: {(ref or '').format(dep=dep)}\n" for dep in deps
    )
    (package / "apm.yml").write_text(
        f"name: {name}\nversion: 1.0.0\n" + (f"dependencies:\n  apm:\n{items}" if deps else "")
    )
    (package / ".claude-plugin" / "plugin.json").write_text(
        f'{{"name": "{name}", "version": "1.0.0"}}\n'
    )
    # a consumer's own pin of the package stays a range: only sibling refs are literal
    (package / "README.md").write_text(f"- git: {OWNER_REPO}/{name}\n  ref: ^1.0.0\n")
    (package / "CHANGELOG.md").write_text("# Changelog\n\n## Unreleased\n")
    (package / "changelog.d" / "1.md").write_text(f"- {name}: a change (#1)\n")


@pytest.mark.parametrize(
    "ref",
    [
        "^1.0.0",  # the range every release before #2767 wrote
        "{dep}-v1.0.0-dev",  # a literal tag of the last release
        "{dep}-v1.0.0-next",  # the old name of `-dev`
        "{dep}-v1.0.0",  # its stable promotion
    ],
)
def test_a_cut_writes_each_sibling_ref_as_its_literal_dev_tag(tmp_path: Path, ref: str) -> None:
    _package(tmp_path, "alpha", ref, deps=("beta", "gamma"))
    _package(tmp_path, "beta", ref, deps=("gamma",))
    _package(tmp_path, "gamma", None)

    releases = cut_release(tmp_path, released="1.0.0", today=TODAY)

    assert {release.version for release in releases} == {"1.0.1"}
    assert_literal_refs(tmp_path, "1.0.1")
    assert (tmp_path / "alpha" / "apm.yml").read_text() == (
        "name: alpha\nversion: 1.0.1\ndependencies:\n  apm:\n"
        f"  - git: {OWNER_REPO}/beta\n    ref: beta-v1.0.1-dev\n"
        f"  - git: {OWNER_REPO}/gamma\n    ref: gamma-v1.0.1-dev\n"
    )
    assert "ref: ^1.0.1" in (tmp_path / "alpha" / "README.md").read_text()


def test_the_check_fails_on_a_range_or_another_versions_tag(tmp_path: Path) -> None:
    """The check the cut tests use has teeth: a `^` ref, or a literal tag of another version, fails it."""
    _package(tmp_path, "alpha", "^1.0.1", deps=("beta",))
    _package(tmp_path, "beta", None)
    with pytest.raises(AssertionError, match=r"\^1\.0\.1"):
        assert_literal_refs(tmp_path, "1.0.1")
    (tmp_path / "alpha" / "apm.yml").write_text(
        (tmp_path / "alpha" / "apm.yml").read_text().replace("^1.0.1", "beta-v1.0.0-dev")
    )
    with pytest.raises(AssertionError, match="beta-v1.0.0-dev"):
        assert_literal_refs(tmp_path, "1.0.1")


def test_a_cut_of_this_repository_leaves_no_range_in_any_package(tmp_path: Path) -> None:
    """A release dry run on a scratch copy of this repository's packages: every sibling ref becomes the new
    release's literal tag, and no `^` ref survives in any package's `apm.yml`."""
    for package in packages(REPOSITORY):
        for relative in RELEASE_FILES:
            source = package / relative
            if source.is_file():
                (tmp_path / package.name / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, tmp_path / package.name / relative)
        (tmp_path / package.name / "changelog.d").mkdir(exist_ok=True)
    (tmp_path / "engineering" / "changelog.d" / "1.md").write_text("- a pending entry (#1)\n")
    current = yaml.safe_load((REPOSITORY / "engineering" / "apm.yml").read_text())["version"]

    [version] = {
        release.version for release in cut_release(tmp_path, released=current, today=TODAY)
    }

    assert version != current
    assert_literal_refs(tmp_path, version)
    for package in packages(tmp_path):
        assert "^" not in (package / "apm.yml").read_text(), package.name


def test_the_main_branch_pins_siblings_at_the_newest_releases_literal_tags() -> None:
    """Between releases, main's `apm.yml` files name the literal sibling tags of the release they carry."""
    version = yaml.safe_load((REPOSITORY / "engineering" / "apm.yml").read_text())["version"]
    assert_literal_refs(REPOSITORY, version)
    assert sibling_tag("loop", version) == f"loop-v{version}-dev"


def _stub_apm(tmp_path: Path, exit_code: int) -> Path:
    """An `apm` that saves the manifest it was asked to install and exits `exit_code`."""
    seen = tmp_path / "seen.yml"
    apm = tmp_path / "apm"
    apm.write_text(
        f'#!/bin/sh\necho "apm $*" > "{tmp_path}/args"\ncp apm.yml "{seen}"\n'
        f'echo "No tags on {OWNER_REPO} satisfy" >&2\nexit {exit_code}\n'
    )
    apm.chmod(0o755)
    return apm


def test_install_alone_passes_when_the_tagged_package_installs(tmp_path: Path) -> None:
    apm = _stub_apm(tmp_path, 0)
    install_alone("engineering", "engineering-v1.2.3-dev", apm=str(apm))
    assert (tmp_path / "args").read_text() == "apm install\n"
    manifest = yaml.safe_load((tmp_path / "seen.yml").read_text())
    assert manifest["dependencies"]["apm"] == [
        {"git": f"{OWNER_REPO}/engineering", "ref": "engineering-v1.2.3-dev"}
    ]  # the tagged package alone, at its literal tag


def test_install_alone_fails_when_the_tagged_package_does_not_install(tmp_path: Path) -> None:
    apm = _stub_apm(tmp_path, 1)
    with pytest.raises(QualificationError, match="(?s)does not install alone.*No tags on"):
        install_alone("loop", "loop-v1.2.3-dev", apm=str(apm))


def test_release_check_installs_unless_told_not_to(monkeypatch: pytest.MonkeyPatch) -> None:
    """`release-check` installs the tagged package after its metadata checks; `--no-install` is the pre-push
    check, before the tags exist on the forge for apm to resolve."""
    calls = []
    monkeypatch.setattr(cli, "validate_release_candidate", lambda *_a: calls.append("validate"))
    monkeypatch.setattr(cli, "install_alone", lambda *a: calls.append(("install", *a)))
    assert cli.main(["release-check", "loop", "loop-v1.2.3-dev"]) == 0
    assert calls == ["validate", ("install", "loop", "loop-v1.2.3-dev")]
    calls.clear()
    assert cli.main(["release-check", "loop", "loop-v1.2.3-dev", "--no-install"]) == 0
    assert calls == ["validate"]

    def fails(*_a: object) -> None:
        raise QualificationError("loop-v1.2.3-dev does not install alone")

    monkeypatch.setattr(cli, "install_alone", fails)
    assert cli.main(["release-check", "loop", "loop-v1.2.3-dev"]) == 4
