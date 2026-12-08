from __future__ import annotations

import sys
from pathlib import Path

import pytest

from engineering.tests.e2e.conformance import (
    ALL_TARGETS,
    ANTIGRAVITY,
    CLAUDE,
    CODEX,
    PACKAGE,
    TargetAdapter,
    assert_catalog_matches,
    file_manifest,
    install_fixture,
    local_reference_failures,
    pack_catalog,
    source_manifest,
)
from engineering.tests.e2e.live_contract import run_agent

pytestmark = pytest.mark.slow  # a real install per test, 4-9 s each (#1610)

WAYFINDER_SUPPORT = {
    "domain-modeling",
    "grilling",
    "prototype",
    "research",
}


@pytest.mark.needs_tool("apm")
def test_apm_targets_receive_complete_canonical_inventory(tmp_path: Path) -> None:
    fixture = install_fixture(tmp_path)
    source = source_manifest()

    for adapter in (CLAUDE, CODEX, ANTIGRAVITY):
        assert_catalog_matches(source, fixture.catalog(adapter))
        assert fixture.catalog(adapter).skill_names == fixture.expected_skills
        assert WAYFINDER_SUPPORT <= fixture.catalog(adapter).skill_names
    consumer_targets, package_targets = fixture.lock_targets()
    assert consumer_targets == sorted(ALL_TARGETS)
    assert package_targets and all(
        targets == sorted(ALL_TARGETS) for targets in package_targets.values()
    ), package_targets


@pytest.mark.needs_tool("apm")
def test_antigravity_target_alone_receives_complete_inventory(tmp_path: Path) -> None:
    """Codex and Antigravity share `.agents/skills/`, so only an install for Antigravity alone proves the packages
    target it: one whose `targets:` lack `antigravity` is skipped and deploys nothing (#3764)."""
    fixture = install_fixture(tmp_path, ("antigravity",))
    source = source_manifest()

    assert not (fixture.consumer / ".claude").exists()
    consumer_targets, package_targets = fixture.lock_targets()
    assert consumer_targets == ["antigravity"]
    assert package_targets and all("antigravity" in targets for targets in package_targets.values())
    assert_catalog_matches(source, fixture.catalog(ANTIGRAVITY))
    assert fixture.catalog(ANTIGRAVITY).skill_names == fixture.expected_skills


@pytest.mark.needs_tool("apm")
@pytest.mark.parametrize("mutation", ["omit", "corrupt"])
def test_complete_inventory_rejects_symmetric_target_mutation(
    mutation: str,
    tmp_path: Path,
) -> None:
    fixture = install_fixture(tmp_path)
    source = source_manifest()
    relative = Path("prototype/agents/openai.yaml")
    for adapter in (CLAUDE, CODEX):
        target = fixture.catalog(adapter).root / relative
        if mutation == "omit":
            target.unlink()
        else:
            target.write_bytes(b"corrupt")

    for adapter in (CLAUDE, CODEX):
        with pytest.raises(AssertionError, match=str(relative)):
            assert_catalog_matches(source, fixture.catalog(adapter))


@pytest.mark.needs_tool("apm")
def test_wayfinder_is_byte_identical_across_canonical_and_targets(tmp_path: Path) -> None:
    fixture = install_fixture(tmp_path)
    source = (PACKAGE / "skills" / "wayfinder" / "SKILL.md").read_bytes()

    assert fixture.catalog(CLAUDE).file_bytes("wayfinder") == source
    assert fixture.catalog(CODEX).file_bytes("wayfinder") == source


@pytest.mark.needs_tool("apm")
def test_deployed_relative_references_and_packaged_scripts_resolve(tmp_path: Path) -> None:
    fixture = install_fixture(tmp_path)
    source = source_manifest()

    for adapter in (CLAUDE, CODEX):
        for root in fixture.catalog(adapter).roots:
            assert local_reference_failures(root) == []
    assert fixture.catalog(CLAUDE).script_manifest
    assert_catalog_matches(source, fixture.catalog(CLAUDE))
    assert_catalog_matches(source, fixture.catalog(CODEX))


@pytest.mark.needs_tool("apm")
@pytest.mark.parametrize("mutation", ["omit", "corrupt"])
def test_neutral_catalog_adapter_detects_artifact_mutation(
    mutation: str,
    tmp_path: Path,
) -> None:
    package_before = file_manifest(PACKAGE / "skills")
    dependency = PACKAGE / "tests" / "consumer" / "apm.yml"
    dependency_before = dependency.read_bytes()
    artifact = pack_catalog(tmp_path)
    adapter = TargetAdapter("catalog-reader-fixture", Path("skills"))
    catalog = adapter.catalog(artifact)
    assert_catalog_matches(package_before, catalog)

    target = catalog.root / "prototype" / "agents" / "openai.yaml"
    if mutation == "omit":
        target.unlink()
    else:
        target.write_bytes(b"corrupt")

    with pytest.raises(AssertionError, match="prototype/agents/openai.yaml"):
        assert_catalog_matches(package_before, catalog)
    assert file_manifest(PACKAGE / "skills") == package_before
    assert dependency.read_bytes() == dependency_before
    assert "catalog-reader-fixture" not in (PACKAGE / "apm.yml").read_text()


@pytest.mark.needs_tool("apm")
def test_installation_does_not_leak_global_catalog_content(tmp_path: Path) -> None:
    fixture = install_fixture(tmp_path)

    assert fixture.global_catalogs_before == fixture.global_catalogs_after


# Codex runs in an isolated home; Claude Code keeps the user's, where its login lives (the keychain on macOS), and
# cuts their settings with --setting-sources instead (#3764).
@pytest.mark.parametrize(("agent", "isolated"), [("claude", False), ("codex", True)])
def test_run_agent_uses_isolated_config_without_stderr_assumptions(
    agent: str,
    isolated: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir = tmp_path / "agent-bin"
    bin_dir.mkdir()
    executable = bin_dir / agent
    executable.write_text(
        f"#!{sys.executable}\n"
        "import os\n"
        "from pathlib import Path\n"
        "print(f\"HOME={os.environ['HOME']}\")\n"
        "print(f\"CLAUDE_CONFIG_DIR={os.environ.get('CLAUDE_CONFIG_DIR')}\")\n"
        "print(f\"CODEX_HOME={os.environ['CODEX_HOME']}\")\n"
        'print(f"CWD={Path.cwd()}")\n'
    )
    executable.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{Path('/usr/bin')}:{Path('/bin')}")
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    repo = tmp_path / "repository"
    repo.mkdir()

    result = run_agent(agent, "fixture prompt", repo)

    assert result.exit_code == 0
    assert result.activation_skills == ()
    assert result.evidence_paths == ()
    assert f"CWD={repo}" in result.stdout
    assert (f"HOME={Path.home()}\n" not in result.stdout) is isolated
    assert ("CLAUDE_CONFIG_DIR=None" in result.stdout) is not isolated
