"""Lockstep releases (#1861, #3156): `cut-release` bumps every package to one unified version, `release-verify`
refuses anything but that fold, and `release-tags`/`release-check` enforce lockstep tagging across all packages."""

from __future__ import annotations

import datetime
import json
import os
import subprocess
from pathlib import Path

import pytest

from tools.capability_pack import cli
from tools.capability_pack.qualify import ConfigurationError, validate_release_candidate
from tools.capability_pack.release import (
    LOCKSTEP_NO_CHANGES,
    check_changelog_names,
    cut_release,
    latest_released_version,
    packages,
    release_tags,
    verify_release,
)

TODAY = datetime.date(2026, 11, 22)


def _git(repo: Path, *arguments: str) -> str:
    environment = os.environ | {
        "GIT_AUTHOR_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "Fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
    }
    return subprocess.run(
        ["git", *arguments], cwd=repo, env=environment, check=True, capture_output=True, text=True
    ).stdout.strip()


def _package(
    repo: Path,
    name: str,
    version: str,
    entries: dict[str, str],
    *,
    depends_on: tuple[str, ...] = (),
) -> None:
    package = repo / name
    (package / ".claude-plugin").mkdir(parents=True)
    (package / "changelog.d").mkdir()
    # a comment and key order a YAML dump would lose: the version writer changes the version line only
    deps = ""
    if depends_on:
        items = "".join(
            f"  - git: kzarzycki/agent-skills/{dep}\n    ref: ^{version}\n" for dep in depends_on
        )
        deps = f"dependencies:\n  apm:\n{items}"
    (package / "apm.yml").write_text(
        f"name: {name}\nversion: {version}  # bumped by the release\ndescription: '{name} package'\n{deps}"
    )
    (package / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": name, "version": version, "description": "x"}, indent=2) + "\n"
    )
    (package / "README.md").write_text(
        f"dependencies:\n  apm:\n    - git: kzarzycki/agent-skills/{name}\n      ref: ^{version}\n"
    )
    (package / "CHANGELOG.md").write_text(
        f"# Changelog\n\n## Unreleased\n\nNew entries are files in changelog.d/.\n\n## {version} - 2026-01-01\n\n- old\n"
    )
    (package / "changelog.d" / "README.md").write_text("# Unreleased changelog entries\n")
    for issue, text in entries.items():
        (package / "changelog.d" / f"{issue}.md").write_text(text + "\n")


def _repository(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _package(
        repo,
        "alpha",
        "1.0.0",
        {"12": "- alpha: second (#12)", "3": "- alpha: first (#3)"},
        depends_on=("beta", "gamma"),
    )
    _package(repo, "beta", "1.0.0", {"7": "- beta: only (#7)"})
    _package(repo, "gamma", "1.0.0", {})  # nothing pending: bumped in lockstep
    (repo / "other.txt").write_text("not a package\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")
    for tag in ("alpha-v1.0.0", "beta-v1.0.0", "gamma-v1.0.0"):
        _git(repo, "tag", tag)
    return repo


def _cut_and_commit(repo: Path, magnitude: str = "patch") -> str:
    releases = cut_release(repo, magnitude=magnitude, today=TODAY)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", f"chore(release): v{releases[0].version}")
    return _git(repo, "rev-parse", "HEAD")


def test_cut_release_bumps_every_package_in_lockstep(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    releases = cut_release(repo, today=TODAY)

    assert [(r.package, r.version, r.entries) for r in releases] == [
        ("alpha", "1.0.1", ("3", "12")),
        ("beta", "1.0.1", ("7",)),
        ("gamma", "1.0.1", ()),
    ]
    alpha = repo / "alpha"
    assert (alpha / "CHANGELOG.md").read_text() == (
        "# Changelog\n\n## Unreleased\n\nNew entries are files in changelog.d/.\n\n"
        "## 1.0.1 - 2026-11-22\n\n- alpha: first (#3)\n- alpha: second (#12)\n\n"
        "## 1.0.0 - 2026-01-01\n\n- old\n"
    )
    assert sorted(p.name for p in (alpha / "changelog.d").iterdir()) == ["README.md"]
    assert (alpha / "apm.yml").read_text() == (
        "name: alpha\nversion: 1.0.1  # bumped by the release\ndescription: 'alpha package'\n"
        "dependencies:\n  apm:\n"
        "  - git: kzarzycki/agent-skills/beta\n    ref: beta-v1.0.1-dev\n"
        "  - git: kzarzycki/agent-skills/gamma\n    ref: gamma-v1.0.1-dev\n"
    )
    assert json.loads((alpha / ".claude-plugin" / "plugin.json").read_text())["version"] == "1.0.1"
    assert "ref: ^1.0.1" in (alpha / "README.md").read_text()
    gamma = repo / "gamma"
    assert "version: 1.0.1" in (gamma / "apm.yml").read_text()
    assert json.loads((gamma / ".claude-plugin" / "plugin.json").read_text())["version"] == "1.0.1"
    assert (gamma / "CHANGELOG.md").read_text() == (
        "# Changelog\n\n## Unreleased\n\nNew entries are files in changelog.d/.\n\n"
        f"## 1.0.1 - 2026-11-22\n\n{LOCKSTEP_NO_CHANGES}\n\n"
        "## 1.0.0 - 2026-01-01\n\n- old\n"
    )


def test_cut_release_minor_and_refusals(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    assert [r.version for r in cut_release(repo, magnitude="minor", dry_run=True)] == [
        "1.1.0",
        "1.1.0",
        "1.1.0",
    ]
    assert _git(repo, "status", "--porcelain") == ""  # a dry run writes nothing
    _cut_and_commit(repo)
    with pytest.raises(ConfigurationError, match="nothing to release"):
        cut_release(repo)


def test_cut_release_honors_unified_baseline_ahead_of_last_tag(tmp_path: Path) -> None:
    """When manifests are bumped ahead of the highest tag (e.g. 0.36.0 over 0.35.15), the next cut releases at that
    baseline and subsequent cuts increment from it."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _package(repo, "alpha", "0.36.0", {"3156": "- alpha: lockstep (#3156)"})
    _package(repo, "beta", "0.36.0", {})
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "baseline")
    _git(repo, "tag", "alpha-v0.35.15-next")
    _git(repo, "tag", "beta-v0.1.43-next")

    base = _git(repo, "rev-parse", "HEAD")
    _cut_and_commit(repo, "patch")
    releases = verify_release(repo, base)
    assert [(r.package, r.version) for r in releases] == [("alpha", "0.36.0"), ("beta", "0.36.0")]
    tags = release_tags(repo)
    assert tags == ["alpha-v0.36.0", "beta-v0.36.0"]
    for tag in tags:
        _git(repo, "tag", f"{tag}-dev")
    assert latest_released_version(repo) == "0.36.0"

    (repo / "beta" / "changelog.d" / "3200.md").write_text("- beta: next (#3200)\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "entry")
    next_releases = cut_release(repo, today=TODAY)
    assert [(r.package, r.version) for r in next_releases] == [
        ("alpha", "0.36.1"),
        ("beta", "0.36.1"),
    ]


def test_verify_accepts_the_fold_and_its_tags_pass_release_check(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    base = _git(repo, "rev-parse", "HEAD")
    _cut_and_commit(repo, "minor")

    releases = verify_release(repo, base)
    assert [(r.package, r.version) for r in releases] == [
        ("alpha", "1.1.0"),
        ("beta", "1.1.0"),
        ("gamma", "1.1.0"),
    ]
    tags = release_tags(repo)
    assert tags == ["alpha-v1.1.0", "beta-v1.1.0", "gamma-v1.1.0"]

    _git(repo, "tag", "alpha-v1.1.0")
    with pytest.raises(ConfigurationError, match="beta-v1.1.0 is not tagged"):
        validate_release_candidate(repo / "alpha", "alpha-v1.1.0")
    _git(repo, "tag", "beta-v1.1.0")
    with pytest.raises(ConfigurationError, match="gamma-v1.1.0 is not tagged"):
        validate_release_candidate(repo / "alpha", "alpha-v1.1.0")
    _git(repo, "tag", "gamma-v1.1.0")
    for tag in tags:
        validate_release_candidate(repo / tag.split("-v")[0], tag)


def test_a_commit_tagged_only_dev_passes_the_tag_check_and_counts_as_the_last_release(
    tmp_path: Path,
) -> None:
    """#2678: `-dev` tags are releases: the tag check accepts them, and the next version moves past them."""
    repo = _repository(tmp_path)
    _cut_and_commit(repo, "minor")
    _git(repo, "tag", "alpha-v1.1.0-dev")
    with pytest.raises(ConfigurationError, match="beta-v1.1.0 is not tagged"):
        validate_release_candidate(repo / "alpha", "alpha-v1.1.0-dev")
    _git(repo, "tag", "beta-v1.1.0-dev")
    _git(repo, "tag", "gamma-v1.1.0-dev")
    validate_release_candidate(repo / "alpha", "alpha-v1.1.0-dev")
    validate_release_candidate(repo / "beta", "beta-v1.1.0-dev")
    validate_release_candidate(repo / "gamma", "gamma-v1.1.0-dev")
    assert latest_released_version(repo) == "1.1.0"
    with pytest.raises(ConfigurationError, match="must match"):
        validate_release_candidate(repo / "alpha", "alpha-v1.1.0-rc")


def test_a_commit_tagged_with_old_next_tags_still_passes_the_tag_check(tmp_path: Path) -> None:
    """#3334: the `-next` tags cut before `-dev` replaced them stay releases, so a rerun of the check on one passes."""
    repo = _repository(tmp_path)
    _cut_and_commit(repo, "minor")
    for package in ("alpha", "beta", "gamma"):
        _git(repo, "tag", f"{package}-v1.1.0-next")
    validate_release_candidate(repo / "alpha", "alpha-v1.1.0-next")
    assert latest_released_version(repo) == "1.1.0"


@pytest.mark.parametrize(
    "edit",
    [
        "other.txt",  # a file outside any package
        "alpha/CHANGELOG.md",  # a reworded release section
        "alpha/apm.yml",  # a version no fold picks, set in both manifests
        "beta/changelog.d/7.md",  # an entry left behind
    ],
)
def test_verify_refuses_a_hand_edit_beyond_the_fold(tmp_path: Path, edit: str) -> None:
    repo = _repository(tmp_path)
    base = _git(repo, "rev-parse", "HEAD")
    cut_release(repo, today=TODAY)
    path = repo / edit
    if edit.endswith("apm.yml"):
        for pkg in ("alpha", "beta", "gamma"):
            for manifest in (
                repo / pkg / "apm.yml",
                repo / pkg / ".claude-plugin" / "plugin.json",
            ):
                manifest.write_text(manifest.read_text().replace("1.0.1", "1.0.5"))
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((path.read_text() if path.exists() else "") + "hand edit\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore(release): edited")

    with pytest.raises(ConfigurationError, match="is not the release cut"):
        verify_release(repo, base)


def test_verify_and_release_tags_refuse_a_release_that_leaves_a_package_out(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    base = _git(repo, "rev-parse", "HEAD")
    cut_release(repo, today=TODAY)
    _git(repo, "add", "alpha")  # beta and gamma are not committed
    _git(repo, "commit", "-m", "chore(release): alpha only")
    _git(repo, "stash", "--include-untracked")

    with pytest.raises(ConfigurationError, match="disagree"):
        verify_release(repo, base)
    with pytest.raises(ConfigurationError, match="disagree"):
        release_tags(repo)


def _adopt_repository(tmp_path: Path, with_adopt: bool) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    entry = "- alpha: new key (#5)"
    if with_adopt:
        entry += "\nadopt: In docs/agents/gatekeeper.md add `select:`.\n  Then run `mise run sync`."
    _package(repo, "alpha", "0.1.0", {"5": entry})
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")
    _git(repo, "tag", "alpha-v0.1.0")
    return repo


def test_cut_release_dry_run_prints_the_section_and_writes_nothing(tmp_path: Path, capsys) -> None:
    repo = _adopt_repository(tmp_path, with_adopt=False)
    assert cli.main(["cut-release", "--root", str(repo), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "alpha 0.1.1 (5)" in out and "- alpha: new key (#5)" in out
    assert _git(repo, "status", "--porcelain") == ""


def test_an_adopt_part_becomes_an_adopt_in_projects_section(tmp_path: Path, capsys) -> None:
    repo = _adopt_repository(tmp_path, with_adopt=True)
    assert cli.main(["cut-release", "--root", str(repo), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert (
        "- alpha: new key (#5)\n\n### Adopt in projects\n\n"
        "- In docs/agents/gatekeeper.md add `select:`.\n  Then run `mise run sync`."
    ) in out
    assert "adopt:" not in out
    assert _git(repo, "status", "--porcelain") == ""
    cut_release(repo, today=TODAY)
    assert "### Adopt in projects" in (repo / "alpha" / "CHANGELOG.md").read_text()


def test_adopt_indentation_survives_the_fold(tmp_path: Path, capsys) -> None:
    repo = _adopt_repository(tmp_path, with_adopt=False)
    (repo / "alpha" / "changelog.d" / "5.md").write_text(
        "- alpha: new key (#5)\nadopt: Add this to docs/agents/gatekeeper.md.\n"
        "  ```yaml\n  select:\n    build_inputs:\n      - src/**\n  ```\n"
    )
    assert cli.main(["cut-release", "--root", str(repo), "--dry-run"]) == 0
    assert (
        "  ```yaml\n  select:\n    build_inputs:\n      - src/**\n  ```" in capsys.readouterr().out
    )


def test_a_plain_bullet_added_to_a_version_with_an_adopt_list_stays_above_it(
    tmp_path: Path,
) -> None:
    repo = _adopt_repository(tmp_path, with_adopt=True)
    cut_release(repo, today=TODAY)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "cut")  # 0.1.1 is cut but not tagged
    (repo / "alpha" / "changelog.d" / "6.md").write_text("- Fix a typo (#6)\n")
    cut_release(repo, today=TODAY)
    text = (repo / "alpha" / "CHANGELOG.md").read_text()
    assert text.index("Fix a typo") < text.index("### Adopt in projects")
    assert text.count("### Adopt in projects") == 1


def test_no_adopt_part_means_no_adopt_section(tmp_path: Path, capsys) -> None:
    repo = _adopt_repository(tmp_path, with_adopt=False)
    cut_release(repo, today=TODAY)
    assert "Adopt in projects" not in (repo / "alpha" / "CHANGELOG.md").read_text()


def test_cli_cut_and_verify(tmp_path: Path, capsys) -> None:
    repo = _repository(tmp_path)
    base = _git(repo, "rev-parse", "HEAD")
    assert cli.main(["cut-release", "--root", str(repo), "--magnitude", "minor"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "alpha 1.1.0 (3 12)",
        "beta 1.1.0 (7)",
        "gamma 1.1.0 (lockstep)",
    ]
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore(release): v1.1.0")
    assert cli.main(["release-verify", "--root", str(repo), "--base", base]) == 0
    assert "is the release cut of" in capsys.readouterr().out
    (repo / "other.txt").write_text("edit\n")
    _git(repo, "commit", "-am", "hand edit")
    assert cli.main(["release-verify", "--root", str(repo), "--base", base]) == 2
    assert "other.txt" in capsys.readouterr().err


def test_an_apm_only_package_is_cut_bumped_and_tagged_in_lockstep(tmp_path: Path) -> None:
    """`engineering-hooks` has no plugin manifest: a lockstep cut still bumps its `apm.yml`, folds its changelog,
    tags it alongside every other package on the commit, and passes `release-check` (#2683, #3156)."""
    repo = _repository(tmp_path)
    hooks = repo / "hooks"
    _package(repo, "hooks", "1.0.0", {"5": "- hooks: first (#5)"})
    (hooks / ".claude-plugin" / "plugin.json").unlink()
    (hooks / ".claude-plugin").rmdir()
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add an apm-only package")
    assert "hooks" in [p.name for p in packages(repo)]
    base = _git(repo, "rev-parse", "HEAD")
    _cut_and_commit(repo)

    releases = verify_release(repo, base)
    assert ("hooks", "1.0.1") in [(r.package, r.version) for r in releases]
    assert "- hooks: first (#5)" in (hooks / "CHANGELOG.md").read_text()
    assert "version: 1.0.1  # bumped by the release" in (hooks / "apm.yml").read_text()
    tags = release_tags(repo)
    assert tags == ["alpha-v1.0.1", "beta-v1.0.1", "gamma-v1.0.1", "hooks-v1.0.1"]
    for tag in tags:
        _git(repo, "tag", tag)
    validate_release_candidate(hooks, "hooks-v1.0.1")


def test_release_tags_skips_a_plugin_only_package(tmp_path: Path) -> None:
    """A directory with a plugin manifest and no `apm.yml` is no APM release: its manifest change names no tag and
    raises nothing, where reading its version would fail (#2683)."""
    repo = _repository(tmp_path)
    plugin_only = repo / "pluginonly" / ".claude-plugin"
    plugin_only.mkdir(parents=True)
    (plugin_only / "plugin.json").write_text(json.dumps({"name": "pluginonly", "version": "1.0.0"}))
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "a plugin-only package")
    assert release_tags(repo) == []


def test_changelog_check_refuses_a_misnamed_entry_with_the_cuts_message(
    tmp_path: Path, capsys
) -> None:
    repo = _repository(tmp_path)
    assert cli.main(["changelog-check", "--root", str(repo)]) == 0
    (repo / "gamma" / "changelog.d" / "foo.md").write_text("- gamma: stray\n")
    assert cli.main(["changelog-check", "--root", str(repo)]) == 2
    message = "gamma/changelog.d entries must be named <issue>.md: foo.md"
    assert message in capsys.readouterr().err
    with pytest.raises(ConfigurationError, match="must be named <issue>.md: foo.md"):
        cut_release(repo)  # the cut refuses with the same rule


def test_the_repos_own_changelog_entries_are_named_for_issues() -> None:
    check_changelog_names(Path(__file__).resolve().parents[2])


def test_the_repos_own_packages_share_one_lockstep_version() -> None:
    """All released capability-pack packages in this repository must stay on one unified version (#3156)."""
    from tools.capability_pack.release import _current_version

    root = Path(__file__).resolve().parents[2]
    versions = {pkg.name: _current_version(pkg) for pkg in packages(root)}
    assert len(set(versions.values())) == 1, f"packages drifted out of lockstep: {versions}"
