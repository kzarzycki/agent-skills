"""practice.build schema validation, in parity with practice.test (gatekeeper.py & loop_config.py, #4597)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals, gatekeeper_md

OMNIGENT_SCRIPTS = Path(__file__).parents[2] / "omnigent" / "skills" / "omnigent-agents" / "scripts"
if str(OMNIGENT_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(OMNIGENT_SCRIPTS))
import loop_config


@pytest.mark.parametrize(
    "yaml_val, expected",
    [
        ("tdd", "tdd"),
        ('"none"', "none"),
        ("none", "none"),
        ("external/heavy-build", "external/heavy-build"),
        ("[tdd, executing-plans]", ["tdd", "executing-plans"]),
        ("[solo]", ["solo"]),
    ],
)
def test_practice_build_accepts_string_none_and_non_empty_list(
    yaml_val: str, expected: Any
) -> None:
    parsed = approvals.settings(gatekeeper_md(f"practice:\n  build: {yaml_val}\n"))
    assert parsed["practice"]["build"] == expected
    loop_config.validate_gatekeeper({"practice": {"build": expected}}, ".gatekeeper.yml")


@pytest.mark.parametrize(
    "yaml_val, py_val",
    [
        ('""', ""),
        ('"   "', "   "),
        ("[]", []),
        ('[""]', [""]),
        ('["  "]', ["  "]),
        ("[tdd, 123]", ["tdd", 123]),
        ("[tdd, null]", ["tdd", None]),
        ("123", 123),
        ("true", True),
        ("{skill: tdd}", {"skill": "tdd"}),
        ("null", None),
    ],
)
def test_practice_build_refuses_malformed_types_and_empty_values(
    yaml_val: str, py_val: Any
) -> None:
    with pytest.raises(approvals.Refused, match=r"practice\.build"):
        approvals.settings(gatekeeper_md(f"practice:\n  build: {yaml_val}\n"))
    with pytest.raises(loop_config.ConfigError, match=r"practice\.build"):
        loop_config.validate_gatekeeper({"practice": {"build": py_val}}, ".gatekeeper.yml")


def test_practice_build_refusal_does_not_name_test() -> None:
    with pytest.raises(approvals.Refused) as raised:
        approvals.settings(gatekeeper_md("practice:\n  build: ''\n  test: tdd\n"))
    assert "practice.build" in str(raised.value)
    assert "practice.test" not in str(raised.value)


def test_practice_build_and_test_validate_together() -> None:
    parsed = approvals.settings(gatekeeper_md("practice:\n  build: [a, b]\n  test: none\n"))
    assert parsed["practice"] == {"build": ["a", "b"], "test": "none"}
    with pytest.raises(approvals.Refused, match=r"practice\.test"):
        approvals.settings(gatekeeper_md("practice:\n  build: a\n  test: []\n"))
