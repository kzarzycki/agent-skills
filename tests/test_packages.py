"""Every package split out of engineering (#615) publishes one consistent package in both formats, is in the
marketplace, declares the same dependencies to APM and to Claude Code, and packs and installs for Claude Code and
Codex with the skills of the packages it depends on beside its own."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import yaml

from engineering.tests.test_consumer_e2e import (
    SLUG,
    _copy_package,
    _dependencies,
    _file_manifest,
    _isolated_env,
    _publish,
    _run,
    _write_manifest,
)

REPOSITORY = Path(__file__).resolve().parents[1]
PACKAGES = (
    "gatekeeper",
    "guards",
    "loop",
    "github",
    "chief-of-staff",
    "omnigent",
    "resources",
    "cloud-run",
    "agents",
    "vendoring",
)
# Every copy of `_installed.py`, the one resolver for a skill another package ships (#4021): skills install separately
# and none may import another's, so each skill folder whose scripts need one holds an identical copy.
RESOLVERS = [
    "agents/skills/orchestrating-agents/scripts/_installed.py",
    "chief-of-staff/skills/chief-of-staff/scripts/_installed.py",
    "cloud-run/skills/cloud-run/scripts/_installed.py",
    "engineering/skills/chief-of-staff/scripts/_installed.py",
    "engineering/skills/engineering-loop/scripts/_installed.py",
    "engineering/skills/omnigent-telemetry/scripts/_installed.py",
    "gatekeeper/skills/gatekeeper/scripts/_installed.py",
    "github/skills/github-tracker/scripts/_installed.py",
    "loop/skills/engineering-loop/scripts/_installed.py",
    "omnigent/skills/omnigent-agents/scripts/_installed.py",
]
# Each script path engineering 0.25.0 shipped that moved, an unchanged consumer command on it, and the script it now
# runs, as a skills directory holds them. The old path stays for one release line (user story 6).
FORWARDED = [
    (
        "engineering-loop/scripts/approvals.py",
        ["check", "build", "--help"],
        "gatekeeper/scripts/gatekeeper.py",
    ),
    (
        "engineering-loop/scripts/approvals.py",
        ["brief", "--help"],
        "engineering-loop/scripts/loop.py",
    ),
    (
        "engineering-loop/scripts/approvals.py",
        ["release", "--help"],
        "engineering-loop/scripts/loop.py",
    ),
    # stdin and a refusal's exit code pass through: an unfinished report is refused with 1
    (
        "engineering-loop/scripts/approvals.py",
        ["report", "/dev/stdin"],
        "gatekeeper/scripts/gatekeeper.py",
    ),
    (
        "engineering-loop/scripts/gatekeeper.py",
        ["check", "build", "--help"],
        "gatekeeper/scripts/gatekeeper.py",
    ),
    ("engineering-loop/scripts/board.py", ["--help"], "github-tracker/scripts/board.py"),
    ("engineering-loop/scripts/labels.py", ["--help"], "github-tracker/scripts/labels.py"),
    ("engineering-loop/scripts/browse.py", ["--help"], "browsing/scripts/browse.py"),
    ("engineering-loop/scripts/acceptance.py", ["--help"], "gatekeeper/scripts/acceptance.py"),
    ("engineering-loop/scripts/rulesets.py", ["--help"], "github-tracker/scripts/rulesets.py"),
    (
        "orchestrating-agents/scripts/claude_cloud.py",
        ["--help"],
        "cloud-run/scripts/claude_cloud.py",
    ),
    (
        "orchestrating-agents/scripts/omnigent_agent.py",
        ["--help"],
        "omnigent-agents/scripts/omnigent_agent.py",
    ),
    # a project's pre-commit check of its .gatekeeper.yml and loop.yml runs this path (#5011)
    (
        "omnigent-agents/scripts/loop_config.py",
        ["check"],
        "orchestrating-agents/scripts/loop_config.py",
    ),
]


def manifests(name: str) -> tuple[dict, dict]:
    package = REPOSITORY / name
    return (
        yaml.safe_load((package / "apm.yml").read_text()),
        json.loads((package / ".claude-plugin" / "plugin.json").read_text()),
    )


def skills(package: Path) -> set[str]:
    return {path.parent.name for path in package.glob("skills/*/SKILL.md")}


@pytest.mark.parametrize("name", PACKAGES)
def test_both_formats_publish_the_same_package(name: str) -> None:
    apm, plugin = manifests(name)
    assert apm["name"] == plugin["name"] == name
    assert apm["version"] == plugin["version"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", apm["version"])
    assert apm["description"] == plugin["description"]
    assert apm["targets"] == ["claude", "codex", "antigravity"]
    assert skills(REPOSITORY / name)
    assert list((REPOSITORY / name / "changelog.d").glob("*.md")), (
        "each package keeps its own changelog.d"
    )


SKILL_PACKAGES = sorted(
    path.parent.name
    for path in REPOSITORY.glob("*/apm.yml")
    if any(path.parent.glob("skills/*/SKILL.md"))
)


@pytest.mark.parametrize("name", SKILL_PACKAGES)
def test_every_skill_package_installs_for_antigravity(name: str) -> None:
    """APM skips a package whose `targets:` miss every target a consumer authorizes, so a project that targets only
    Antigravity got no skill while the list was `[claude, codex]` (#3764). APM names the target `antigravity`: its help
    lists `agy`, which `apm install --target agy` rejects."""
    targets = yaml.safe_load((REPOSITORY / name / "apm.yml").read_text())["targets"]
    assert "antigravity" in targets
    assert "agy" not in targets


def test_skill_packages_include_every_package_that_ships_skills() -> None:
    assert {*PACKAGES, "engineering"} <= set(SKILL_PACKAGES)


# CI runs a package's tests only if pyproject.toml lists them by hand: a package left out of `testpaths` passed CI
# without its tests running (#4788). A package is a folder with an `apm.yml`, as SKILL_PACKAGES reads it.
def packages_with_tests(repository: Path = REPOSITORY) -> list[str]:
    return sorted(
        path.parent.name
        for path in repository.glob("*/apm.yml")
        if (path.parent / "tests").is_dir()
    )


TESTED_PACKAGES = packages_with_tests()


def unlisted_tests(pyproject: Path, repository: Path = REPOSITORY) -> dict[str, list[str]]:
    """Each package under `repository` that has a `tests/` folder but is missing from `pyproject`'s `testpaths` or
    `[tool.coverage.run] source`, as the line to add, keyed by the list it is missing from."""
    config = tomllib.loads(pyproject.read_text())
    testpaths = set(config["tool"]["pytest"]["ini_options"]["testpaths"])
    source = set(config["tool"]["coverage"]["run"]["source"])
    packages = packages_with_tests(repository)
    return {
        "testpaths": [
            f'{name}: add "{name}/tests" to [tool.pytest.ini_options] testpaths'
            for name in packages
            if f"{name}/tests" not in testpaths
        ],
        "coverage": [
            f'{name}: add "{name}" to [tool.coverage.run] source'
            for name in packages
            if name not in source
        ],
    }


def without_entry(pyproject: Path, key: str, entry: str, tmp_path: Path) -> Path:
    """A temporary copy of `pyproject` with `entry` removed from the list `key = [...]`."""
    text = pyproject.read_text()
    line = next(line for line in text.splitlines() if line.startswith(f"{key} = ["))
    assert f'"{entry}"' in line
    dropped = re.sub(rf'"{re.escape(entry)}",\s*|,\s*"{re.escape(entry)}"', "", line, count=1)
    copy = tmp_path / "pyproject.toml"
    copy.write_text(text.replace(line, dropped))
    return copy


def test_tested_packages_find_every_package_with_tests() -> None:
    assert {"engineering", "gatekeeper", "loop", "resources"} <= set(TESTED_PACKAGES)


def test_every_package_with_tests_is_in_testpaths() -> None:
    missing = unlisted_tests(REPOSITORY / "pyproject.toml")["testpaths"]
    assert not missing, "CI never runs these packages' tests:\n" + "\n".join(missing)


def test_every_package_with_tests_is_in_coverage_source() -> None:
    missing = unlisted_tests(REPOSITORY / "pyproject.toml")["coverage"]
    assert not missing, "the nightly measures none of these packages:\n" + "\n".join(missing)


@pytest.mark.parametrize("name", TESTED_PACKAGES)
def test_a_package_dropped_from_testpaths_is_named(name: str, tmp_path: Path) -> None:
    copy = without_entry(REPOSITORY / "pyproject.toml", "testpaths", f"{name}/tests", tmp_path)
    assert unlisted_tests(copy) == {
        "testpaths": [f'{name}: add "{name}/tests" to [tool.pytest.ini_options] testpaths'],
        "coverage": [],
    }


@pytest.mark.parametrize("name", TESTED_PACKAGES)
def test_a_package_dropped_from_coverage_source_is_named(name: str, tmp_path: Path) -> None:
    copy = without_entry(REPOSITORY / "pyproject.toml", "source", name, tmp_path)
    assert unlisted_tests(copy) == {
        "testpaths": [],
        "coverage": [f'{name}: add "{name}" to [tool.coverage.run] source'],
    }


def test_a_package_without_tests_needs_no_entry(tmp_path: Path) -> None:
    (tmp_path / "docs-only").mkdir()
    (tmp_path / "docs-only" / "apm.yml").write_text("name: docs-only\n")
    (tmp_path / "tested").mkdir()
    (tmp_path / "tested" / "apm.yml").write_text("name: tested\n")
    (tmp_path / "tested" / "tests").mkdir()
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(
        '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n[tool.coverage.run]\nsource = ["tests"]\n'
    )
    assert unlisted_tests(pyproject, tmp_path) == {
        "testpaths": ['tested: add "tested/tests" to [tool.pytest.ini_options] testpaths'],
        "coverage": ['tested: add "tested" to [tool.coverage.run] source'],
    }


@pytest.mark.parametrize("name", (*PACKAGES, "engineering"))
def test_apm_and_claude_code_declare_the_same_dependencies(name: str) -> None:
    """APM names a sibling by its subdirectory of this repo and the same release's `<name>-vX.Y.Z-dev` tag (#2767);
    Claude Code by its plugin name, resolved in the same marketplace."""
    apm, plugin = manifests(name)
    assert all(
        item["git"].startswith(f"{SLUG}/")
        and item["ref"] == f"{item['git'].removeprefix(f'{SLUG}/')}-v{apm['version']}-dev"
        for item in apm["dependencies"]["apm"]
    )
    assert [
        item["git"].removeprefix(f"{SLUG}/")
        for item in apm["dependencies"]["apm"]
        if item["git"]
        not in (
            f"{SLUG}/guards-hooks",
            f"{SLUG}/cloud-run-hooks",
        )  # APM only: Claude Code never loads these hooks
    ] == plugin.get("dependencies", [])
    assert set(plugin.get("dependencies", [])) <= set(PACKAGES)


@pytest.mark.parametrize("name", PACKAGES)
def test_the_marketplace_lists_the_package(name: str) -> None:
    marketplace = json.loads((REPOSITORY / ".claude-plugin" / "marketplace.json").read_text())
    assert [p["source"] for p in marketplace["plugins"] if p["name"] == name] == [f"./{name}"]


@pytest.mark.parametrize("name", PACKAGES)
def test_every_scripts_folder_with_python_ignores_its_bytecode(name: str) -> None:
    """An importer writes bytecode into an installed skill's `scripts/`; its `.gitignore` keeps that out of the
    consumer's git (#428, #3786). No skill ships a `__pycache__` of its own, which apm 0.39 would drop anyway."""
    package = REPOSITORY / name
    folders = {path.parent for path in package.glob("skills/**/*.py")}
    assert (
        sorted(
            str(f.relative_to(package))
            for f in folders
            if not (f / ".gitignore").is_file()
            or (f / ".gitignore").read_text() != "__pycache__/\n"
        )
        == []
    )
    assert [p for p in package.glob("skills/**/__pycache__") if p.is_file()] == []


def test_every_copy_of_the_resolver_is_listed_and_the_same() -> None:
    """A copy left out of the list could drift; a script folder with none would fall back to an inline copy."""
    found = sorted(
        path.relative_to(REPOSITORY).as_posix()
        for path in REPOSITORY.glob("*/skills/*/scripts/_installed.py")
        if not path.relative_to(REPOSITORY)
        .parts[0]
        .startswith(".")  # this repo's install of a released pack
    )
    assert found == sorted(RESOLVERS)
    assert len({(REPOSITORY / copy).read_bytes() for copy in RESOLVERS}) == 1


def test_the_gatekeepers_job_tracker_is_the_agents_packages_byte_for_byte() -> None:
    """`job.py` is the orchestrating-agents skill's (#5011), but `gatekeeper.py` runs each check through it as a module
    and may name no other plane's skill, so its package, which installs alone, ships the same file."""
    copies = (
        "agents/skills/orchestrating-agents/scripts/job.py",
        "gatekeeper/skills/gatekeeper/scripts/job.py",
    )
    assert len({(REPOSITORY / copy).read_bytes() for copy in copies}) == 1


@pytest.mark.parametrize("copy", RESOLVERS)
def test_the_resolver_finds_a_skill_in_claude_codes_cache(copy: str, tmp_path: Path) -> None:
    """Claude Code installs each plugin at `<marketplace>/<plugin>/<version>/` in its cache and marks a version an
    update replaced with `.orphaned_at`: the newest version of a plugin of its own marketplace that isn't orphaned
    wins, and with none the script exits naming the skill."""
    package, script = copy.split("/", 1)
    marketplace = tmp_path / "cache" / "kzarzycki-agent-skills"
    copied = marketplace / package / "0.1.0" / script
    copied.parent.mkdir(parents=True)
    (marketplace / package / "0.1.0" / ".claude-plugin").mkdir()
    (marketplace / package / "0.1.0" / ".claude-plugin" / "plugin.json").write_text("{}")
    for version, age in (("0.1.0", 300), ("0.2.0", 200), ("0.3.0", 100)):
        skill = marketplace / "shipper" / version / "skills" / "shipped"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("shipped")
        os.utime(skill, (time.time() - age,) * 2)
    (marketplace / "shipper" / "0.3.0" / ".orphaned_at").write_text("0")
    copied.write_bytes((REPOSITORY / copy).read_bytes())
    spec = importlib.util.spec_from_file_location("resolver", copied)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert (
        module.installed("shipped")
        == (marketplace / "shipper" / "0.2.0" / "skills" / "shipped" / "scripts").resolve()
    )
    for version in ("0.1.0", "0.2.0"):
        (marketplace / "shipper" / version / ".orphaned_at").write_text("0")
    with pytest.raises(SystemExit, match="needs the `shipped` skill"):
        module.installed("shipped")


@pytest.mark.timeout(300)
@pytest.mark.needs_tool("apm")
def test_a_project_pinned_to_engineering_keeps_the_old_script_paths(tmp_path: Path) -> None:
    """Each old path runs its new script with the same arguments, stdin, output and exit code, after one deprecation
    line, in both APM targets; the new path prints none, so no forwarder was imported in its place."""
    env = _isolated_env(tmp_path)
    source = tmp_path / "source"
    _copy_package(source)
    _publish(tmp_path, env, source)
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    version = yaml.safe_load((source / "engineering" / "apm.yml").read_text())["version"]
    _write_manifest(consumer / "apm.yml", {"git": f"{SLUG}/engineering", "ref": f"^{version}"})
    _run(["apm", "install"], cwd=consumer, env=env)

    def run(path: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(path), *args],
            cwd=consumer,
            env=env,
            input="an unfinished report\n",
            capture_output=True,
            text=True,
            check=False,
        )

    def deployed(skills: Path, relative: str) -> Path:
        """Claude gets gatekeeper from its native plugin under apm 0.38.1+ (#2284), and no loose copy."""
        loose = skills / relative
        plugin = next((consumer / ".agents/plugins").glob(f"*/skills/{relative}"), None)
        return plugin if plugin and not loose.exists() else loose

    # 48 runs, each about 0.5 s of its own CPU (each compiles the 18k-line gatekeeper.py, as a script run as __main__ or
    # by runpy gets no bytecode cache): serial, they took 19 of this test's 24 s, 33.5 s on a loaded nightly (#4202).
    # They share nothing, so they run at once; each is still asserted on its own.
    cases = [
        (target, old, args, new)
        for target in (".claude", ".agents")
        for old, args, new in FORWARDED
    ]
    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as pool:
        runs = [
            (
                pool.submit(run, consumer / target / "skills" / old, args),
                pool.submit(run, deployed(consumer / target / "skills", new), args),
            )
            for target, old, args, new in cases
        ]
    for (target, old, args, new), (was_run, now_run) in zip(cases, runs, strict=True):
        was, now = was_run.result(), now_run.result()
        deprecation = (
            f"{old} is deprecated: run the `{new.split('/')[0]}` skill's {new.split('/', 1)[1]}\n"
        )
        assert (was.returncode, was.stdout, was.stderr) == (
            now.returncode,
            now.stdout,
            deprecation + now.stderr,
        ), f"{target}/skills/{old} {' '.join(args)}"
        assert "deprecated" not in now.stderr


def native_plugins(project: Path) -> list[str]:
    """What Claude Code would load from a plugin cached until `/reload-plugins`, not from the project's
    `.claude/skills/` (#4288): apm 0.38.1+ installs a package it reads as a whole Claude plugin into
    `.agents/plugins/<name>/` and enables it in settings.json (#2284)."""
    settings = project / ".claude" / "settings.json"
    enabled = json.loads(settings.read_text()).get("enabledPlugins") if settings.is_file() else {}
    return sorted([*(p.name for p in (project / ".agents/plugins").glob("*")), *(enabled or {})])


def test_this_repo_holds_its_own_pack_as_loose_skills() -> None:
    assert native_plugins(REPOSITORY) == []
    assert {"engineering-loop", "gatekeeper", "guards"} <= {
        path.parent.name for path in (REPOSITORY / ".claude/skills").glob("*/SKILL.md")
    }


@pytest.mark.slow
@pytest.mark.timeout(300)
@pytest.mark.needs_tool("apm")
def test_this_repos_own_apm_yml_installs_loose_skills_only(tmp_path: Path) -> None:
    """Every package apm.yml names, selected as it selects them, at this checkout's content."""
    env = _isolated_env(tmp_path)
    source = tmp_path / "source"
    manifest = yaml.safe_load((REPOSITORY / "apm.yml").read_text())
    manifest["includes"] = []
    for item in manifest["dependencies"]["apm"]:
        name = item["git"].removeprefix(f"{SLUG}/")
        item["ref"] = (
            f"{name}-v{yaml.safe_load((REPOSITORY / name / 'apm.yml').read_text())['version']}"
        )
        shutil.copytree(
            REPOSITORY / name, source / name, ignore=shutil.ignore_patterns("__pycache__", "tests")
        )
    for package in _dependencies():  # one new since the pins (`agents`) comes only as a dependency
        if not (source / package.name).exists():
            shutil.copytree(
                package,
                source / package.name,
                ignore=shutil.ignore_patterns("__pycache__", "tests"),
            )
    _publish(tmp_path, env, source)
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    (consumer / "apm.yml").write_text(yaml.safe_dump(manifest, sort_keys=False))
    _run(["apm", "install"], cwd=consumer, env=env)
    assert native_plugins(consumer) == []
    shipped = set().union(*(skills(package) for package in source.iterdir()))
    selected = skills(consumer / ".claude")
    assert selected == skills(consumer / ".agents")
    assert {"engineering-loop", "gatekeeper", "guards", "cloud-run", "agent-limits"} <= selected
    assert selected <= shipped


@pytest.mark.parametrize("name", PACKAGES)
@pytest.mark.timeout(300)
@pytest.mark.needs_tool("apm")
def test_the_package_packs_and_installs_for_claude_and_codex(name: str, tmp_path: Path) -> None:
    env = _isolated_env(tmp_path)
    source = tmp_path / "source"
    _copy_package(source)
    if not (
        source / name
    ).exists():  # a package engineering does not depend on, opt-in beside it (`resources`)
        shutil.copytree(
            REPOSITORY / name, source / name, ignore=shutil.ignore_patterns("__pycache__")
        )
    _publish(tmp_path, env, source)
    package = source / name

    packed = tmp_path / "packed"
    _run(["apm", "pack", "--output", str(packed)], cwd=package, env=env)
    [bundle] = [path.parent for path in packed.rglob("plugin.json")]
    assert _file_manifest(bundle / "skills") == _file_manifest(package / "skills")

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    version = manifests(name)[0]["version"]
    _write_manifest(consumer / "apm.yml", {"git": f"{SLUG}/{name}", "ref": f"^{version}"})
    _run(["apm", "install"], cwd=consumer, env=env)
    expected = skills(package).union(*(skills(dep) for dep in _dependencies(package)))
    assert skills(consumer / ".claude") == expected
    assert native_plugins(consumer) == []
    assert skills(consumer / ".agents") == expected
    lock = (consumer / "apm.lock.yaml").read_text()
    _run(["apm", "install", "--frozen"], cwd=consumer, env=env)
    assert (consumer / "apm.lock.yaml").read_text() == lock


# The first apm that deploys a Claude-format plugin whole to `.agents/plugins/<name>/` (project scope) instead of
# into the one skills directory, which puts a skill's dependency out of its sibling folder's reach (#2284).
NATIVE_PLUGIN_APM = "0.38.1"


@pytest.fixture(scope="session")
def native_plugin_apm(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A bin folder holding an apm that installs plugins natively, whatever apm the host pins for its own use."""
    tools = tmp_path_factory.mktemp("apm-tool")
    env = {**os.environ, "UV_TOOL_DIR": str(tools / "tools"), "UV_TOOL_BIN_DIR": str(tools / "bin")}
    _run(["uv", "tool", "install", f"apm-cli=={NATIVE_PLUGIN_APM}"], cwd=tools, env=env)
    return tools / "bin"


@pytest.mark.slow
@pytest.mark.timeout(300)
@pytest.mark.needs_tool("uv")
def test_the_deployed_loop_scripts_find_gatekeeper_when_apm_installs_it_as_a_plugin(
    tmp_path: Path, native_plugin_apm: Path
) -> None:
    """In a repo `apm install`ed with `targets: [claude]` that lists gatekeeper itself without a `skills:` selection,
    gatekeeper lands in `.agents/plugins/gatekeeper/`, not beside engineering-loop: every script deployed for
    engineering-loop still runs. (The pack's own dependencies select gatekeeper's skills, which deploys it loose
    (#3786), but an unselected declaration of it makes it whole again.)"""
    env = _isolated_env(tmp_path)
    env["PATH"] = f"{native_plugin_apm}{os.pathsep}{env['PATH']}"
    source = tmp_path / "source"
    _copy_package(source)
    # the shipped gatekeeper has a `.apm/` directory, so apm 0.39 installs it as a skill (#4922); without it, a package
    # with no dependency is a native plugin, the layout the scripts must still find gatekeeper in
    shutil.rmtree(source / "gatekeeper" / ".apm")
    _publish(tmp_path, env, source)
    # in its own folder: the cache layout's glob reads the consumer's parent, which must not hold `source`
    consumer = tmp_path / "work" / "consumer"
    consumer.mkdir(parents=True)
    version = manifests("engineering")[0]["version"]
    _write_manifest(consumer / "apm.yml", {"git": f"{SLUG}/engineering", "ref": f"^{version}"})
    manifest = yaml.safe_load((consumer / "apm.yml").read_text())
    manifest["targets"] = ["claude"]
    manifest["dependencies"]["apm"].append({"git": f"{SLUG}/gatekeeper", "ref": f"^{version}"})
    (consumer / "apm.yml").write_text(yaml.safe_dump(manifest, sort_keys=False))
    _run(["apm", "install"], cwd=consumer, env=env)

    assert (consumer / ".agents" / "plugins" / "gatekeeper" / "skills" / "gatekeeper").is_dir()
    assert not (consumer / ".claude" / "skills" / "gatekeeper").exists()
    # every deployed script, not engineering-loop's alone: github-tracker's and the agents' find their skills the same way
    scripts = sorted(
        path
        for path in (consumer / ".claude" / "skills").glob("*/scripts/*.py")
        if "installed"
        in path.read_text()  # the scripts that look for another skill; others take no `--help`
    )
    assert scripts
    failed = {}
    for script in scripts:
        run = subprocess.run(
            [sys.executable, str(script), "--help"],
            cwd=consumer,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        # a script may refuse `--help` (board.py exits 2 with its usage); a missing skill or a crash is this test's failure
        if "needs the `" in run.stderr or "Traceback" in run.stderr:
            failed[f"{script.parent.parent.name}/{script.name}"] = run.stderr.strip().splitlines()[
                -1:
            ]
    assert failed == {}


@pytest.mark.parametrize("forwarder", ["loop", "engineering"])
def test_a_forwarded_script_loads_its_own_packages_resolver(forwarder: str, tmp_path: Path) -> None:
    """A consumer can hold loop and github from different releases, so the target's `_installed.py` may differ
    from the forwarder's: the target must run with its own."""
    skills = tmp_path / "skills"
    here = skills / "engineering-loop" / "scripts"
    there = skills / "github-tracker" / "scripts"
    here.mkdir(parents=True)
    there.mkdir(parents=True)
    source = REPOSITORY / forwarder / "skills" / "engineering-loop" / "scripts"
    (here / "board.py").write_text((source / "board.py").read_text())
    (here / "_installed.py").write_text((source / "_installed.py").read_text())
    (skills / "github-tracker" / "SKILL.md").write_text("---\nname: github-tracker\n---\n")
    (there / "_installed.py").write_text("OWN = 'target'\n")
    (there / "board.py").write_text("import _installed\nprint(_installed.OWN)\n")
    done = subprocess.run(
        [sys.executable, str(here / "board.py")],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.stdout.strip() == "target", done.stderr


@pytest.mark.parametrize(
    "folder",
    [
        "loop/skills/engineering-loop",
        "engineering/skills/engineering-loop",
        "agents/skills/orchestrating-agents",
        "engineering/skills/chief-of-staff",
        "engineering/skills/omnigent-telemetry",
        "omnigent/skills/omnigent-agents",
    ],
)
def test_every_forwarder_drops_its_resolver_before_running_its_target(folder: str) -> None:
    """The behaviour is pinned in the test above for one forwarder; the lines are the same in all of them."""
    scripts = REPOSITORY / folder / "scripts"
    forwarders = [
        path for path in sorted(scripts.glob("*.py")) if "runpy.run_path" in path.read_text()
    ]
    assert forwarders
    for path in forwarders:
        text = path.read_text()
        assert (
            0 <= text.find('sys.modules.pop("_installed", None)') < text.find("runpy.run_path(")
        ), path.name


def measured_without(source: list[str]) -> set[str]:
    """The packages of this repo (a top-level folder with `tests/`, `tools` and the top-level `tests`) a coverage `source` list
    leaves out: the nightly's test map would hold none of their scripts (#1400)."""
    packages = {p.name for p in REPOSITORY.iterdir() if (p / "tests").is_dir()} | {"tools", "tests"}
    return packages - set(source)


def coverage_source() -> list[str]:
    import tomllib

    return tomllib.loads((REPOSITORY / "pyproject.toml").read_text())["tool"]["coverage"]["run"][
        "source"
    ]


def test_the_coverage_list_measures_every_package() -> None:
    assert measured_without(coverage_source()) == set()


def test_a_coverage_list_missing_a_package_fails_the_layout_check() -> None:
    assert measured_without([p for p in coverage_source() if p != "gatekeeper"]) == {"gatekeeper"}


def test_the_nightly_measures_the_one_list_with_a_bare_cov() -> None:
    """A `--cov=<package>` of its own would be a second list that can fall behind (#1400)."""
    workflow = yaml.safe_load((REPOSITORY / ".github/workflows/engineering-ci.yml").read_text())
    measured = [
        step["env"]["PYTEST_ADDOPTS"]
        for job in workflow["jobs"].values()
        for step in job["steps"]
        if "--cov-context=test" in step.get("env", {}).get("PYTEST_ADDOPTS", "")
    ]
    assert measured
    for options in measured:
        words = options.split("#")[0].split()
        assert "--cov" in words and not [w for w in words if w.startswith("--cov=")]
