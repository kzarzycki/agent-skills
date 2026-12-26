"""loop_config.py (#4754): a `risk.levels` row's `reviewed_by` passes the pre-commit check with one of the gatekeeper's
values and is refused with any other."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "agents"
    / "skills"
    / "orchestrating-agents"
    / "scripts"
    / "loop_config.py"
)


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("loop_config_reviewed_by_4754", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


LC = _load()


def check(rule: str) -> dict[str, Any]:
    text = f"risk:\n  levels:\n    - {{name: low, reviewed_by: {rule}}}\n"
    return LC.validate_gatekeeper(LC.parse(text, ".gatekeeper.yml"), ".gatekeeper.yml", True)


@pytest.mark.parametrize("rule", ["verifier", "person", "either", "none"])
def test_each_reviewer_passes(rule: str) -> None:
    assert check(rule)["risk"]["levels"][0]["reviewed_by"] == rule


def test_another_value_is_refused_naming_the_key() -> None:
    with pytest.raises(LC.ConfigError) as caught:
        check("anyone")
    assert "risk.levels[0].reviewed_by: 'anyone'" in str(caught.value), str(caught.value)
