"""#2767: a release pins each internal sibling at the same release's literal tag, `ref: <sibling>-vX.Y.Z-dev`, never a
`^` range, since apm matches no range to a prerelease tag and a package a project pins alone then can't install."""

from __future__ import annotations

import re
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


def test_a_release_run_on_a_scratch_repo_pins_every_sibling_at_the_release_tag(
    tmp_path: Path,
) -> None:
    """The Before merge check: the fixture starts with `^` sibling refs, as every package did before #2767."""
    repo = _repository(tmp_path)
    assert sibling_ref_defects(repo, "1.0.1")  # the check sees the `^` refs the fixture starts with

    releases = cut_release(repo, today=TODAY)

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


def test_the_next_release_moves_each_literal_sibling_tag_to_its_own(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    cut_release(repo, today=TODAY)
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
def test_an_earlier_tag_or_a_range_becomes_this_releases_tag(tmp_path: Path, ref: str) -> None:
    repo = _repository(tmp_path)
    apm = repo / "alpha" / "apm.yml"
    apm.write_text(apm.read_text().replace("ref: ^1.0.0", f"ref: {ref}", 1))
    cut_release(repo, today=TODAY)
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
    tmp_path: Path, written: str, read: str
) -> None:
    """The refusal names the ref as the file holds it, and comes before any package is written: the bad ref is in the
    last package, so a cut that refused only on reaching it would have written the others."""
    repo = _repository(tmp_path)
    gamma = repo / "gamma" / "apm.yml"
    gamma.write_text(
        gamma.read_text()
        + f"dependencies:\n  apm:\n  - git: kzarzycki/agent-skills/beta\n    ref: {written}\n"
    )
    _git(repo, "commit", "-am", "a sibling ref the release can't rewrite")
    with pytest.raises(ConfigurationError, match="gamma/apm.yml: sibling beta has ref ") as error:
        cut_release(repo, today=TODAY)
    assert f"has ref {read!r}, which the release can't rewrite to beta-v1.0.1-dev" in str(
        error.value
    )
    assert _git(repo, "status", "--porcelain") == ""


def test_a_dependency_outside_the_pack_keeps_its_ref(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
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
