"""loop_config.py: `verifier.angles` (#5217) is checked in a repo's committed .agents/loop.yml and refused everywhere
else, every other `verifier` key stays the policy's, and a `risk.levels` row may list `angles`."""

from __future__ import annotations

from typing import Any

import pytest
from test_loop_config_reviewed_by import LC

WHERE = ".agents/loop.yml"
FULL = """\
verifier:
  angles:
    security:
      enabled: true
      skill: security-review
      triggers:
        paths: ["**/auth/**"]
        diff_patterns: ['verify\\s*=\\s*False']
        labels: [security]
        risk_levels: [critical]
      skip_label: security:skip
      model_floor: big-model
    migrations: {triggers: {paths: ["db/**"]}}
"""


def check(text: str, layer: str = "repo", strict: bool = True) -> dict[str, Any]:
    found: dict[str, Any] = LC.validate(LC.parse(text, WHERE), WHERE, layer, strict)
    return found


@pytest.mark.parametrize("strict", [True, False])
def test_the_repos_file_declares_angles(strict: bool) -> None:
    assert set(check(FULL, strict=strict)["verifier"]["angles"]) == {"security", "migrations"}


@pytest.mark.parametrize("layer", ["setup", "machine", "checkout", LC.MAIN])
def test_any_other_file_is_refused(layer: str) -> None:
    with pytest.raises(LC.ConfigError, match="read only from the repo's committed"):
        check(FULL, layer)


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("enabled: true", "enabled: yes", "security.enabled: 'yes' is not true or false"),
        ("triggers:\n", "trigers:\n", "security.trigers: unknown key"),
        ("[security]", "security", "triggers.labels: must be a list of strings"),
        ("'verify", "'(verify", "is no regular expression"),
        ("    security:", "    functional:", "functional: not a name of the form"),
        ("  angles:", "  cross_family: required\n  angles:", "cross_family is a repo policy key"),
    ],
)
def test_a_bad_entry_is_refused_naming_its_key(old: str, new: str, said: str) -> None:
    with pytest.raises(LC.ConfigError) as caught:
        check(FULL.replace(old, new, 1))
    assert said in str(caught.value), str(caught.value)


def test_a_risk_level_lists_angles_and_the_policy_defines_none() -> None:
    def policy(text: str) -> Any:
        return LC.validate_gatekeeper(LC.parse(text, ".gatekeeper.yml"), ".gatekeeper.yml", True)

    rows = policy("risk: {levels: [{name: low, angles: [security]}]}\n")["risk"]["levels"]
    assert rows[0]["angles"] == ["security"]
    with pytest.raises(LC.ConfigError, match="verifier.angles: is the loop's, not a merge rule"):
        policy(FULL)
    kept = policy(
        "verifier: {cross_family: required}\n"
    )  # the policy's own `verifier` keys stay its own
    assert kept["verifier"] == {"cross_family": "required"}
