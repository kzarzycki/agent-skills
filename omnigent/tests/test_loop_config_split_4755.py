"""#4755, PR 1 of 2: the pre-commit check of .gatekeeper.yml (loop_config.py) reads the policy's new section names and
still reads each old spelling as its new one, as gatekeeper.py does; the loop's workflow keys get .agents/loop.yml's
`workflow:` section, and the supervisor hands `workflow.stalled_after_hours` to `check stalled` as a flag."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import test_omnigent_agent as base
import yaml

oa = base.omnigent_agent
LC = oa.LOOP_CONFIG
KEYED = [(old, new) for old, new in LC.LEGACY_SPELLINGS.items() if old[1]]
VALUES: dict[str, Any] = {
    "gate": "mise run check-fast",
    "affected": "mise run check-affected",
    "machine_exit": 78,
    "local_ci_env": ["GATE_TIER"],
    "short_seconds": 60,
    "pack_staleness": "refuse",
    "required": False,
    "forge_remote": "fork",
    "pre_land": "python3 scripts/check_fork.py",
    "head_proof": {"status": "gate-ui", "env": ["GATE_UI_TESTS"]},
    "spec_required": False,
    "rerun_pusher": "my-ci-app[bot]",
    "cap": 5,
}


def check(data: dict[str, Any], strict: bool = True) -> dict[str, Any]:
    text = yaml.safe_dump(data, sort_keys=False)
    return LC.validate_gatekeeper(LC.parse(text, ".gatekeeper.yml"), ".gatekeeper.yml", strict)


def test_the_two_spelling_tables_are_one() -> None:
    """gatekeeper.py and loop_config.py read the same old spellings as the same new keys."""
    script = Path(__file__).parents[2] / "gatekeeper" / "skills" / "gatekeeper" / "scripts"
    sys.path.insert(0, str(script))
    try:
        spec = importlib.util.spec_from_file_location("gatekeeper_4755", script / "gatekeeper.py")
        assert spec and spec.loader
        gatekeeper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gatekeeper)
    finally:
        sys.path.remove(str(script))
    assert LC.LEGACY_SPELLINGS == gatekeeper.LEGACY_SPELLINGS


@pytest.mark.parametrize(("old", "new"), KEYED, ids=[f"{o[0]}.{o[1]}" for o, _ in KEYED])
def test_each_old_spelling_passes_the_strict_check_as_its_new_key(
    old: tuple[str, str], new: tuple[str, str]
) -> None:
    value = VALUES[old[1]]
    assert (
        check({old[0]: {old[1]: value}})
        == check({new[0]: {new[1]: value}})
        == {new[0]: {new[1]: value}}
    )


def test_sections_renamed_whole_and_a_branch_entry_are_respelled() -> None:
    assert check({"bot": {"x": {"paths": ["a"]}}}) == {"bot_lanes": {"x": {"paths": ["a"]}}}
    data = check({"targets": {"dev": {"loop": {"spec_required": False}}}})
    assert data == {"branches": {"dev": {"spec": {"required": False}}}}
    assert LC.target_policy(data, "dev") == ({"spec": {"required": False}}, "dev")


@pytest.mark.parametrize(
    "data",
    [
        {"checks": {"gate": "a", "full": "b"}},
        {"bot": {}, "bot_lanes": {}},
        {"branches": {"dev": {"loop": {"pre_land": "a"}, "land": {"pre_land": "b"}}}},
    ],
)
def test_both_spellings_of_one_setting_are_refused_on_any_read(data: dict[str, Any]) -> None:
    with pytest.raises(LC.ConfigError, match="sets both"):
        check(data, strict=False)


def test_workflow_is_the_loops_and_refused_in_the_policy() -> None:
    assert LC.validate(
        {"workflow": {"stalled_after_hours": 6, "session_required": True, "session_field_id": 7}},
        ".agents/loop.yml",
        "repo",
    )
    with pytest.raises(LC.ConfigError, match="workflow.stalled_after_hours"):
        LC.validate({"workflow": {"stalled_after_hours": "six"}}, ".agents/loop.yml", "repo")
    with pytest.raises(LC.ConfigError, match="workflow is an operational key"):
        check({"workflow": {"stalled_after_hours": 6}})


@pytest.mark.parametrize("key", ["cap", "spec_required", "forge_remote"])
def test_an_old_policy_key_in_loop_yml_is_still_named_a_policy_key(key: str) -> None:
    with pytest.raises(LC.ConfigError, match=f"loop.{key} is a repo policy key"):
        LC.validate({"loop": {key: VALUES[key]}}, ".agents/loop.yml", "repo")


def _repo(tmp_path: Path, config: str | None) -> Path:
    root = tmp_path / "repo"
    (root / ".agents").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    if config is not None:
        (root / ".agents" / "loop.yml").write_text(config)
    return root


def test_the_supervisor_passes_the_loops_idle_limit_to_check_stalled(tmp_path: Path) -> None:
    root = _repo(tmp_path, "workflow:\n  stalled_after_hours: 9\n")
    assert oa.stalled_limit(str(root)) == ["--stalled-after-hours", "9"]


@pytest.mark.parametrize(
    "config",
    [None, "backend: omnigent\n", "workflow: [not a map\n"],
    ids=["no file", "unset", "unreadable"],
)
def test_no_idle_limit_leaves_the_gatekeepers_default(tmp_path: Path, config: str | None) -> None:
    assert oa.stalled_limit(str(_repo(tmp_path, config))) == []


@pytest.mark.parametrize("given", [[], "", 0, False])
def test_a_falsy_non_map_new_section_is_refused_not_read_as_empty(given: Any) -> None:
    """As gatekeeper.py's respelled: `verifier: []` beside `loop.cap` is no section to move the cap into."""
    with pytest.raises(LC.ConfigError, match="verifier"):
        check({"loop": {"cap": 5}, "verifier": given})
