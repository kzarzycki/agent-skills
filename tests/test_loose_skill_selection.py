"""Every in-repo package dependency selects its skills by name, so apm deploys them loose on every apm a consumer runs
(#3786).

apm 0.39 installs a package with a `.claude-plugin/plugin.json` and no `apm.yml` dependencies (gatekeeper) as a native
Claude plugin, which is reported not to load in git worktrees or `claude -p`, where loop agents run; a `skills:`
selection on the dependency deploys it loose instead. The selection names each skill: apm's own hint, `skills: ["*"]`,
is a skill literally named `*` on apm 0.30, which then deploys none of the package's skills. A name list that misses a
skill leaves it uninstalled on both, so the list must equal the package's skills.

The repo's root `apm.yml` is out of scope: it pins released tags, whose skills the tree need not hold."""

from __future__ import annotations

import shutil
from pathlib import Path

import yaml

REPOSITORY = Path(__file__).resolve().parents[1]
SLUG = "kzarzycki/agent-skills"


def skills(package: Path) -> list[str]:
    return sorted(path.parent.name for path in package.glob("skills/*/SKILL.md"))


def unselected(repository: Path) -> list[str]:
    """Each `<manifest>: <dependency>` whose `skills:` is not exactly the in-repo dependency's skills, sorted."""
    found = []
    for manifest in sorted(repository.glob("*/apm.yml")):
        for item in yaml.safe_load(manifest.read_text())["dependencies"]["apm"]:
            name = str(item.get("git", "")).removeprefix(f"{SLUG}/")
            expected = skills(repository / name)
            if (
                name != item.get("git")
                and expected
                and sorted(item.get("skills") or []) != expected
            ):
                found.append(f"{manifest.relative_to(repository)}: {name} needs skills: {expected}")
    return found


def test_every_in_repo_dependency_selects_its_skills_by_name() -> None:
    assert unselected(REPOSITORY) == []


def _copy(tmp_path: Path) -> Path:
    for manifest in REPOSITORY.glob("*/apm.yml"):
        package = manifest.parent
        (tmp_path / package.name).mkdir()
        shutil.copy(manifest, tmp_path / package.name / "apm.yml")
        for skill in package.glob("skills/*/SKILL.md"):
            (tmp_path / skill.relative_to(REPOSITORY)).parent.mkdir(parents=True)
            shutil.copy(skill, tmp_path / skill.relative_to(REPOSITORY))
    return tmp_path


def _edit(manifest: Path, dependency: str, change) -> None:
    data = yaml.safe_load(manifest.read_text())
    for item in data["dependencies"]["apm"]:
        if item["git"] == f"{SLUG}/{dependency}":
            change(item)
    manifest.write_text(yaml.safe_dump(data, sort_keys=False))


def test_a_dependency_without_the_selection_fails(tmp_path: Path) -> None:
    repository = _copy(tmp_path)
    assert unselected(repository) == []
    _edit(repository / "github" / "apm.yml", "gatekeeper", lambda item: item.pop("skills"))
    assert unselected(repository) == ["github/apm.yml: gatekeeper needs skills: ['gatekeeper']"]


def test_a_wildcard_or_a_missing_skill_fails(tmp_path: Path) -> None:
    repository = _copy(tmp_path)
    _edit(repository / "loop" / "apm.yml", "gatekeeper", lambda item: item.update(skills=["*"]))
    _edit(
        repository / "loop" / "apm.yml",
        "github",
        lambda item: item.update(skills=["github-tracker"]),
    )
    assert unselected(repository) == [
        "loop/apm.yml: gatekeeper needs skills: ['gatekeeper']",
        "loop/apm.yml: github needs skills: ['gh-quota', 'github-project-board-setup', 'github-tracker']",
    ]


def test_a_new_skill_needs_the_selection_updated(tmp_path: Path) -> None:
    repository = _copy(tmp_path)
    (repository / "gatekeeper" / "skills" / "new-skill").mkdir()
    (repository / "gatekeeper" / "skills" / "new-skill" / "SKILL.md").write_text(
        "---\nname: new-skill\n---\n"
    )
    assert (
        "engineering/apm.yml: gatekeeper needs skills: ['gatekeeper', 'new-skill']"
        in unselected(repository)
    )
