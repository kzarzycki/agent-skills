"""#4021: a pack script resolves the sibling skills of the tree it runs from, and Claude Code's cache under the home
directory only when that tree holds none.

One install (an APM skills directory, a Claude Code plugin cache entry) or one commit (a git checkout of the pack) puts a
script and its siblings there together, so they are consistent; a copy found anywhere else can be another version,
the skew #2485 meant to prevent. Each test lays a tree out under a temp dir, with a fake home whose cache holds a newer
version of the same skill, and calls `installed()` from the tree's own `_installed.py`."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPOSITORY = Path(__file__).resolve().parents[1]
RESOLVER = REPOSITORY / "loop/skills/engineering-loop/scripts/_installed.py"


def skill(folder: Path) -> Path:
    """A skill folder holding its SKILL.md, the marker the resolver reads."""
    (folder / "scripts").mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(folder.name)
    return folder


def plugin(folder: Path) -> Path:
    """A plugin folder holding its manifest, as a checkout and a cache entry hold it."""
    (folder / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    (folder / ".claude-plugin" / "plugin.json").write_text("{}")
    return folder


def resolver(scripts: Path):
    """The shared `_installed.py`, copied into `scripts` (a skill's scripts folder) and loaded from there."""
    scripts.mkdir(parents=True, exist_ok=True)
    shutil.copy(RESOLVER, scripts / "_installed.py")
    spec = importlib.util.spec_from_file_location(
        f"installed_{abs(hash(scripts))}", scripts / "_installed.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fake home whose Claude Code cache holds a newer `gatekeeper` and `omnigent-agents` than any tree."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    for name in ("gatekeeper", "omnigent-agents"):
        folder = skill(home / f".claude/plugins/cache/other/{name}/9.9.9/skills/{name}")
        os.utime(folder, (time.time() + 1000,) * 2)
    return home


def cached(home: Path, name: str = "gatekeeper") -> Path:
    return home / f".claude/plugins/cache/other/{name}/9.9.9/skills/{name}/scripts"


def checkout(root: Path) -> Path:
    """A git checkout of the pack: the marketplace file at its root, each plugin a folder beside the others."""
    (root / ".git").mkdir(parents=True)
    (root / ".claude-plugin").mkdir()
    (root / ".claude-plugin" / "marketplace.json").write_text("{}")
    for name in ("loop", "gatekeeper", "omnigent", "cloud-run"):
        plugin(root / name)
    skill(root / "gatekeeper/skills/gatekeeper")
    skill(
        root / "cloud-run/skills/cloud-run"
    )  # omnigent_agent.py loads its environments client at import (#4758)
    skill(root / "omnigent/skills/omnigent-agents")
    return root


# Each installed layout: where the calling skill's scripts sit, and where its own tree holds the gatekeeper.
def apm_skills(base: Path) -> tuple[Path, Path, Path]:
    """APM's one skills directory in a project."""
    project = base / "project"
    return (
        project / ".agents/skills/engineering-loop/scripts",
        skill(project / ".agents/skills/gatekeeper"),
        project,
    )


def apm_plugins(base: Path) -> tuple[Path, Path, Path]:
    """Native plugins APM deployed to the project's `.agents/plugins/`."""
    plugins = base / "project/.agents/plugins"
    plugin(plugins / "loop")
    plugin(plugins / "gatekeeper")
    return (
        plugins / "loop/skills/engineering-loop/scripts",
        skill(plugins / "gatekeeper/skills/gatekeeper"),
        plugins,
    )


def apm_mixed(base: Path) -> tuple[Path, Path, Path]:
    """A skill APM deployed to `.claude/skills/` whose sibling is a native plugin in the project's `.agents/plugins/`."""
    project = base / "project"
    plugin(project / ".agents/plugins/gatekeeper")
    return (
        project / ".claude/skills/engineering-loop/scripts",
        skill(project / ".agents/plugins/gatekeeper/skills/gatekeeper"),
        project,
    )


def cache_entry(base: Path) -> tuple[Path, Path, Path]:
    """A Claude Code plugin cache entry: the sibling is another plugin of the same marketplace, newest version first,
    and a version an update orphaned never counts."""
    marketplace = base / "plugins/cache/kzarzycki-agent-skills"
    plugin(marketplace / "loop/0.2.0")
    for version, age in (("0.1.0", 300), ("0.2.0", 200), ("0.3.0", 100)):
        os.utime(
            skill(plugin(marketplace / "gatekeeper" / version) / "skills/gatekeeper"),
            (time.time() - age,) * 2,
        )
    (marketplace / "gatekeeper/0.3.0/.orphaned_at").write_text("0")
    return (
        marketplace / "loop/0.2.0/skills/engineering-loop/scripts",
        marketplace / "gatekeeper/0.2.0/skills/gatekeeper",
        marketplace,
    )


def user_level(base: Path) -> tuple[Path, Path, Path]:
    """A user-level skills directory (#2664): its siblings are the skills beside it."""
    skills = base / "user/.agents/skills"
    return skills / "engineering-loop/scripts", skill(skills / "gatekeeper"), skills


LAYOUTS = [apm_skills, apm_plugins, apm_mixed, cache_entry, user_level]


def test_checkout_resolves_its_own_siblings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A script run from a pack checkout resolves its siblings there with no variable set: they share its commit."""
    monkeypatch.setenv("HOME", str(tmp_path / "empty-home"))
    monkeypatch.delenv(
        "GITHUB_WORKSPACE", raising=False
    )  # a CI job's workspace no longer counts for anything
    root = checkout(tmp_path / "pack")
    module = resolver(root / "loop/skills/engineering-loop/scripts")
    assert (
        module.installed("gatekeeper") == (root / "gatekeeper/skills/gatekeeper/scripts").resolve()
    )
    assert (
        module.installed("omnigent-agents")
        == (root / "omnigent/skills/omnigent-agents/scripts").resolve()
    )
    assert module.checkout() is True


@pytest.mark.parametrize("layout", LAYOUTS, ids=lambda layout: layout.__name__)
def test_installed_tree_never_resolves_outside_it(layout, tmp_path: Path, home: Path) -> None:
    """A script in an installed tree resolves its tree's copy, never the home cache's newer one nor a developer
    checkout beside it (#2485's case); with no copy in the tree the home cache answers, and a checkout beside the tree
    never does."""
    beside = checkout(tmp_path / "dev-checkout")
    scripts, own, tree = layout(tmp_path)
    module = resolver(scripts)
    found = module.installed("gatekeeper")
    assert found == (own / "scripts").resolve()
    assert found.is_relative_to(tree.resolve()) and not found.is_relative_to(home)
    assert module.checkout() is False
    # the tree holds no omnigent-agents: the home cache's copy, never the checkout's beside the tree
    assert module.installed("omnigent-agents") == cached(home, "omnigent-agents").resolve()
    assert not module.installed("omnigent-agents").is_relative_to(beside)


def test_checkout_prefers_its_own_over_a_cached_copy(tmp_path: Path, home: Path) -> None:
    """A checkout with a newer cached copy of a sibling in the home cache still uses its own."""
    root = checkout(tmp_path / "pack")
    module = resolver(root / "loop/skills/engineering-loop/scripts")
    assert cached(home).is_dir()
    assert (
        module.installed("gatekeeper") == (root / "gatekeeper/skills/gatekeeper/scripts").resolve()
    )


def test_the_home_cache_counts_only_when_the_tree_holds_none(tmp_path: Path, home: Path) -> None:
    root = tmp_path / "pack"
    (root / ".git").mkdir(parents=True)
    (root / ".claude-plugin").mkdir()
    (root / ".claude-plugin" / "marketplace.json").write_text("{}")
    module = resolver(root / "loop/skills/engineering-loop/scripts")
    assert module.in_tree("gatekeeper") is None
    assert module.installed("gatekeeper") == cached(home).resolve()


def test_a_checkout_never_resolves_a_checkout_beside_it(tmp_path: Path, home: Path) -> None:
    """A checkout without the skill takes the home cache's copy, never one in another checkout beside it: only a
    plugin cache entry reads the folders above its plugin."""
    checkout(tmp_path / "dev-checkout")
    root = tmp_path / "pack"
    (root / ".git").mkdir(parents=True)
    (root / ".claude-plugin").mkdir()
    (root / ".claude-plugin" / "marketplace.json").write_text("{}")
    plugin(root / "loop")
    module = resolver(root / "loop/skills/engineering-loop/scripts")
    assert module.installed("gatekeeper") == cached(home).resolve()


def test_a_refusal_names_the_skill_to_install_and_no_variable(tmp_path: Path, home: Path) -> None:
    """No tree holds the skill and the home cache has none: the script exits naming the skill to install, the same in
    a checkout as anywhere else."""
    for scripts in (
        checkout(tmp_path / "pack") / "loop/skills/engineering-loop/scripts",
        tmp_path / "project/.agents/skills/engineering-loop/scripts",
    ):
        with pytest.raises(SystemExit) as stop:
            resolver(scripts).installed("absent-skill")
        assert str(stop.value.code).endswith(
            "needs the `absent-skill` skill: install the package that ships it"
        )


def run_copy(scripts: Path, name: str, home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run(
        [sys.executable, str(scripts / name), *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("where", ["checkout", "installed"])
def test_one_shot_still_rewords_the_refusal(where: str, tmp_path: Path) -> None:
    """one_shot.py catches the resolver's refusal and names where it looked and how to provide the gatekeeper."""
    root = tmp_path / "root"
    if where == "checkout":
        (root / ".git").mkdir(parents=True)
        (root / ".claude-plugin").mkdir()
        (root / ".claude-plugin" / "marketplace.json").write_text("{}")
    scripts = root / "loop/skills/engineering-loop/scripts"
    scripts.mkdir(parents=True)
    for name in ("one_shot.py", "_installed.py"):
        shutil.copy(RESOLVER.parent / name, scripts / name)
    run = run_copy(scripts, "one_shot.py", tmp_path / "empty-home", "--help")
    assert run.returncode == 1
    assert "needs the `gatekeeper` skill and found none" in run.stderr
    assert "AGENT_SKILLS_GATEKEEPER_DIR" in run.stderr and "counts only" not in run.stderr


def copy_skill(source: str, scripts: Path) -> Path:
    """A shipped skill's scripts folder, copied whole to `scripts`, with its SKILL.md marker."""
    shutil.copytree(REPOSITORY / source, scripts, ignore=shutil.ignore_patterns("__pycache__"))
    (scripts.parent / "SKILL.md").write_text("x")
    return scripts


def load(path: Path):
    spec = importlib.util.spec_from_file_location(f"copy_{abs(hash(path))}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up there
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("where", ["checkout", "installed"])
def test_the_gatekeeper_resolves_from_its_own_tree(where: str, tmp_path: Path, home: Path) -> None:
    """gatekeeper.py imports the folded resolver from its own folder: a checkout's or an install's sibling skill, and
    a refusal with no note when neither the tree nor the cache holds one."""
    if where == "checkout":
        root = checkout(tmp_path / "pack")
        shutil.rmtree(root / "gatekeeper/skills/gatekeeper/scripts")
        scripts = copy_skill(
            "gatekeeper/skills/gatekeeper/scripts", root / "gatekeeper/skills/gatekeeper/scripts"
        )
        sibling = skill(root / "github/skills/github-tracker")
    else:
        skills = tmp_path / "project/.claude/skills"
        scripts = copy_skill("gatekeeper/skills/gatekeeper/scripts", skills / "gatekeeper/scripts")
        sibling = skill(skills / "github-tracker")
    module = load(scripts / "gatekeeper.py")
    assert module.installed_scripts("github-tracker") == (sibling / "scripts").resolve()
    assert module.installed_scripts("omnigent-agents") == (
        (root / "omnigent/skills/omnigent-agents/scripts").resolve()
        if where == "checkout"
        else cached(home, "omnigent-agents").resolve()
    )
    shutil.rmtree(sibling)
    sys.modules.pop("board", None)
    with pytest.raises(OSError) as refused:
        module.board()
    assert (
        str(refused.value)
        == "board.py is the `github-tracker` skill's: install the package that ships it"
    )


@pytest.mark.parametrize("where", ["checkout", "installed"])
def test_pin_update_resolves_from_its_own_tree(
    where: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "empty-home"))
    if where == "checkout":
        root = checkout(tmp_path / "pack")
        shutil.rmtree(root / "omnigent")
        scripts = copy_skill(
            "chief-of-staff/skills/chief-of-staff/scripts",
            root / "cos/skills/chief-of-staff/scripts",
        )
        sibling = root / "omnigent/skills/omnigent-agents"
    else:
        skills = tmp_path / "project/.agents/skills"
        scripts = copy_skill(
            "chief-of-staff/skills/chief-of-staff/scripts", skills / "chief-of-staff/scripts"
        )
        sibling = skills / "omnigent-agents"
    monkeypatch.syspath_prepend(str(scripts))  # its sibling cos_values
    module = load(scripts / "pin_update.py")
    with pytest.raises(module.PinError) as refused:
        module.installed_omnigent()
    assert (
        str(refused.value) == "needs the `omnigent-agents` skill: install the package that ships it"
    )
    skill(sibling)
    (sibling / "scripts/omnigent_agent.py").write_text("")
    assert module.installed_omnigent() == (sibling / "scripts/omnigent_agent.py").resolve()


def test_the_driver_refuses_a_service_from_a_checkout_naming_the_cached_copy(
    tmp_path: Path, home: Path
) -> None:
    """#2761 without the variable or the own-script exception: a checkout is refused, naming the home cache's copy;
    an installed copy is its own service script."""
    root = checkout(tmp_path / "pack")
    shutil.rmtree(root / "omnigent/skills/omnigent-agents")
    shutil.rmtree(root / "cloud-run/skills/cloud-run")
    copy_skill("cloud-run/skills/cloud-run/scripts", root / "cloud-run/skills/cloud-run/scripts")
    scripts = copy_skill(
        "omnigent/skills/omnigent-agents/scripts", root / "omnigent/skills/omnigent-agents/scripts"
    )
    driver = load(scripts / "omnigent_agent.py")
    assert (
        driver.installed("gatekeeper") == (root / "gatekeeper/skills/gatekeeper/scripts").resolve()
    )
    with pytest.raises(Exception, match="run it from the installed copy") as refused:
        driver.service_script()
    assert str(cached(home, "omnigent-agents") / "omnigent_agent.py") in str(refused.value)
    installed = copy_skill(
        "omnigent/skills/omnigent-agents/scripts",
        tmp_path / "project/.agents/skills/omnigent-agents/scripts",
    )
    copy_skill(
        "cloud-run/skills/cloud-run/scripts", tmp_path / "project/.agents/skills/cloud-run/scripts"
    )
    assert (
        load(installed / "omnigent_agent.py").service_script()
        == (installed / "omnigent_agent.py").resolve()
    )
