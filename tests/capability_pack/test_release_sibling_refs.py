"""#2767: a release pins each internal sibling at the same release's literal tag, `ref: <sibling>-vX.Y.Z-dev`, never a
`^` range, since apm matches no range to a prerelease tag and a package a project pins alone then can't install."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
import yaml

from tests.capability_pack.test_release import TODAY, _git, _package, _repository
from tools.capability_pack.qualify import ConfigurationError
from tools.capability_pack.release import (
    OWNER_REPO,
    cut_release,
    packages,
    sibling_tag,
    verify_release,
)

ROOT = Path(__file__).resolve().parents[2]
# the fixture repo's packages are all tagged 1.0.0: a cut told so runs no `git tag --list`
RELEASED = "1.0.0"


@pytest.fixture(scope="session")
def _template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """test_release's fixture repo (alpha needing beta and gamma at `^1.0.0`), built once per session."""
    return _repository(tmp_path_factory.mktemp("sibling-refs"))


@pytest.fixture
def repo(_template: Path, tmp_path: Path) -> Path:
    """A copy of the fixture repo, its `.git` included, for one test."""
    return Path(shutil.copytree(_template, tmp_path / "repo", symlinks=True))


def _files(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and ".git" not in path.relative_to(root).parts
    }


def sibling_ref_defects(root: Path, version: str) -> list[str]:
    """Every `ref:` in a package's `apm.yml` under `root` that is a `^` range, and every sibling ref that isn't
    `<sibling>-v<version>-dev`."""
    names = {package.name for package in packages(root)}
    defects = []
    for package in packages(root):
        text = (package / "apm.yml").read_text()
        defects += [
            f"{package.name}: {line.strip()}"
            for line in text.splitlines()
            if re.match(r"\s*(?:-\s+)?ref:\s*['\"]?\^", line)
        ]
        for entry in (yaml.safe_load(text).get("dependencies") or {}).get("apm") or []:
            sibling = str(entry.get("git", "")).removeprefix(f"{OWNER_REPO}/")
            if sibling in names and entry.get("ref") != f"{sibling}-v{version}-dev":
                defects.append(f"{package.name}: {sibling} at {entry.get('ref')}")
    return defects


def test_a_release_run_on_a_scratch_repo_pins_every_sibling_at_the_release_tag(repo: Path) -> None:
    """The Before merge check: the fixture starts with `^` sibling refs, as every package did before #2767."""
    assert sibling_ref_defects(repo, "1.0.1")  # the check sees the `^` refs the fixture starts with

    releases = cut_release(repo, today=TODAY, released=RELEASED)

    assert {release.version for release in releases} == {"1.0.1"}
    assert sibling_ref_defects(repo, "1.0.1") == []
    assert (
        (repo / "alpha" / "apm.yml")
        .read_text()
        .endswith(
            "  - git: kzarzycki/agent-skills/beta\n    ref: beta-v1.0.1-dev\n"
            "  - git: kzarzycki/agent-skills/gamma\n    ref: gamma-v1.0.1-dev\n"
        )
    )
    # the package's own pin in its README is a consumer's line, not a sibling ref, and keeps its range
    assert "ref: ^1.0.1" in (repo / "alpha" / "README.md").read_text()


# slow: commits each release with git, and verify_release exports both trees with `git archive`
@pytest.mark.slow
def test_the_next_release_moves_each_literal_sibling_tag_to_its_own(repo: Path) -> None:
    cut_release(repo, today=TODAY, released=RELEASED)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore(release): v1.0.1")
    (repo / "beta" / "changelog.d" / "40.md").write_text("- beta: next (#40)\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "entry")
    base = _git(repo, "rev-parse", "HEAD")

    cut_release(repo, magnitude="minor", released="1.0.1", today=TODAY)

    assert sibling_ref_defects(repo, "1.1.0") == []
    _git(repo, "commit", "-am", "chore(release): v1.1.0")
    assert {r.version for r in verify_release(repo, base, released="1.0.1")} == {"1.1.0"}


@pytest.mark.parametrize(
    "ref", ["beta-v0.9.0-dev", "beta-v1.0.0", "beta-v1.0.0-next", "^1.0.0  # range"]
)
def test_an_earlier_tag_or_a_range_becomes_this_releases_tag(repo: Path, ref: str) -> None:
    apm = repo / "alpha" / "apm.yml"
    apm.write_text(apm.read_text().replace("ref: ^1.0.0", f"ref: {ref}", 1))
    cut_release(repo, today=TODAY, released=RELEASED)
    assert sibling_ref_defects(repo, "1.0.1") == []


@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("main", "main"),
        ("'^1.0.0'", "^1.0.0"),  # quoted: no form the release writes
        ("^1.0.0-dev", "^1.0.0-dev"),  # a prerelease range is a range too
        ("beta-v1.0.0-dev.1", "beta-v1.0.0-dev.1"),
    ],
)
def test_a_sibling_ref_the_release_cant_rewrite_refuses_the_cut_before_any_write(
    repo: Path, written: str, read: str
) -> None:
    """The refusal names the ref as the file holds it, and comes before any package is written: the bad ref is in the
    last package, so a cut that refused only on reaching it would have written the others."""
    gamma = repo / "gamma" / "apm.yml"
    gamma.write_text(
        gamma.read_text()
        + f"dependencies:\n  apm:\n  - git: kzarzycki/agent-skills/beta\n    ref: {written}\n"
    )
    before = _files(repo)
    with pytest.raises(ConfigurationError, match="gamma/apm.yml: sibling beta has ref ") as error:
        cut_release(repo, today=TODAY, released=RELEASED)
    assert f"has ref {read!r}, which the release can't rewrite to beta-v1.0.1-dev" in str(
        error.value
    )
    assert _files(repo) == before


def test_a_dependency_outside_the_pack_keeps_its_ref(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _package(repo, "alpha", "1.0.0", {"1": "- alpha (#1)"})
    apm = repo / "alpha" / "apm.yml"
    apm.write_text(
        apm.read_text() + "dependencies:\n  apm:\n  - git: someone/else/pkg\n    ref: ^2.0.0\n"
    )
    cut_release(repo, today=TODAY, released="1.0.0")
    assert "  - git: someone/else/pkg\n    ref: ^2.0.0\n" in apm.read_text()


def test_sibling_tag_names_the_dev_tag_of_the_release() -> None:
    assert sibling_tag("engineering-hooks", "0.37.1") == "engineering-hooks-v0.37.1-dev"


def test_the_repos_own_packages_pin_their_siblings_at_the_newest_release_tag() -> None:
    """main's `apm.yml` files name the literal tags of the release they are at, which every release keeps so."""
    versions = {
        yaml.safe_load((package / "apm.yml").read_text())["version"] for package in packages(ROOT)
    }
    assert len(versions) == 1
    [version] = versions
    assert sibling_ref_defects(ROOT, version) == []


def test_the_manual_release_tags_the_dev_line_first_and_promotes_stable_onto_the_same_commit() -> (
    None
):
    """A release commit's sibling refs name `-dev` tags, so the by-hand steps cut and check those first; a stable tag
    pushed alone would name siblings that don't exist yet."""
    text = (ROOT / "engineering" / "RELEASING.md").read_text()
    manual = text[text.index("By hand, on the commit that gets tagged") :]
    first_tag = re.search(r"git tag -a (\S+)", manual)
    assert first_tag and first_tag.group(1) == "<package>-vX.Y.Z-dev"
    assert "release-check --no-install <package> <package>-vX.Y.Z-dev" in manual
    assert "release-check <package> <package>-vX.Y.Z-dev" in manual
    stable = manual.index("git tag -a <package>-vX.Y.Z -m")
    assert (
        manual.index("git push origin") < stable
    )  # the dev tags are on origin before any stable tag
    assert "same commit" in manual[stable - 200 : stable]
