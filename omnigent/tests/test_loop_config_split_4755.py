"""#4755: the pre-commit check of .gatekeeper.yml (loop_config.py) reads the policy's new section names and refuses
each old key naming its replacement, as gatekeeper.py does; the loop's workflow keys get .agents/loop.yml's
`workflow:` section, and the supervisor hands `workflow.stalled_after_hours` to `check stalled` as a flag."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
import test_omnigent_agent as base
import yaml

oa = base.omnigent_agent
LC = oa.LOOP_CONFIG
KEYED = [(old, new) for old, new in LC.RENAMED.items() if old[1]]
VALUES: dict[str, Any] = {
    "gate": "mise run check-fast",
    "affected": "mise run check-affected",
    "machine_exit": 78,
    "local_ci_env": ["GATE_TIER"],
    "pack_staleness": "refuse",
    "required": False,
    "forge_remote": "fork",
    "pre_land": "python3 scripts/check_fork.py",
    "head_proof": {"status": "gate-ui", "env": ["GATE_UI_TESTS"]},
    "spec_required": False,
    "rerun_pusher": "my-ci-app[bot]",
}


def check(data: dict[str, Any], strict: bool = True) -> dict[str, Any]:
    text = yaml.safe_dump(data, sort_keys=False)
    return LC.validate_gatekeeper(LC.parse(text, ".gatekeeper.yml"), ".gatekeeper.yml", strict)


def test_the_two_spelling_tables_are_one() -> None:
    """gatekeeper.py and loop_config.py refuse the same old keys, naming the same new ones."""
    script = Path(__file__).parents[2] / "gatekeeper" / "skills" / "gatekeeper" / "scripts"
    sys.path.insert(0, str(script))
    try:
        spec = importlib.util.spec_from_file_location("gatekeeper_4755", script / "gatekeeper.py")
        assert spec and spec.loader
        gatekeeper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gatekeeper)
    finally:
        sys.path.remove(str(script))
    assert LC.RENAMED == gatekeeper.RENAMED and LC.TO_WORKFLOW == gatekeeper.TO_WORKFLOW


@pytest.mark.parametrize(("old", "new"), KEYED, ids=[f"{o[0]}.{o[1]}" for o, _ in KEYED])
@pytest.mark.parametrize("strict", [True, False])
def test_each_old_key_is_refused_on_any_read_naming_its_new_key(
    old: tuple[str, str], new: tuple[str, str], strict: bool
) -> None:
    with pytest.raises(LC.ConfigError) as refused:
        check({old[0]: {old[1]: VALUES[old[1]]}}, strict=strict)
    assert str(refused.value) == (
        f".gatekeeper.yml: {old[0]}.{old[1]}: is renamed (#4755): write it as {new[0]}.{new[1]}"
    )


def test_the_new_names_pass_the_strict_check() -> None:
    data = {
        "checks": {"full": "a", "changed": "b", "not_ready_exit": 78, "env": ["X"]},
        "land": {"require_trail": False, "remote": "fork"},
        "spec": {"required": False},
        "verifier": {"cross_family": "required"},
        "bot_lanes": {"x": {"paths": ["a"]}},
        "branches": {"dev": {"spec": {"required": False}}},
    }
    assert check(data) == data
    assert LC.target_policy(data, "dev")[0]["spec"] == {"required": False}


@pytest.mark.parametrize(
    ("data", "said"),
    [
        ({"bot": {}}, ".gatekeeper.yml: bot: is renamed (#4755): write it as bot_lanes"),
        ({"targets": {}}, ".gatekeeper.yml: targets: is renamed (#4755): write it as branches"),
        (
            {"branches": {"dev": {"loop": {"pre_land": "a"}}}},
            ".gatekeeper.yml: branches.dev: loop.pre_land: is renamed (#4755): write it as land.pre_land",
        ),
        (
            {"loop": {"session_required": True}},
            (
                ".gatekeeper.yml: loop.session_required: is the loop's, not a merge rule (#4755): move it to"
                " .agents/loop.yml as workflow.session_required"
            ),
        ),
    ],
)
def test_renamed_sections_entries_and_workflow_keys_are_refused(
    data: dict[str, Any], said: str
) -> None:
    with pytest.raises(LC.ConfigError) as refused:
        check(data, strict=False)
    assert str(refused.value) == said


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


@pytest.mark.parametrize("key", ["spec_required", "forge_remote", "session_required"])
def test_an_old_policy_key_in_loop_yml_is_still_named_a_policy_key(key: str) -> None:
    with pytest.raises(LC.ConfigError, match=f"loop.{key} is a repo policy key"):
        LC.validate({"loop": {key: VALUES.get(key, True)}}, ".agents/loop.yml", "repo")


@pytest.mark.parametrize("key", ["test_paths", "exempt_paths"])
def test_head_proof_takes_lists_of_end_to_end_test_and_exempt_globs(key: str) -> None:
    """#5306: both optional, as gatekeeper.py reads them."""
    proof = {"status": "gate-ui", "env": ["GATE_UI_TESTS"]}
    check({"land": {"head_proof": proof}})
    check({"land": {"head_proof": {**proof, key: ["e2e/**"]}}})
    for bad in ("e2e/**", [1], [""], True):
        with pytest.raises(LC.ConfigError, match=f"land.head_proof.{key}: must be a list of str"):
            check({"land": {"head_proof": {**proof, key: bad}}})
