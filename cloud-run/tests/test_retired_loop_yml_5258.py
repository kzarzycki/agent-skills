"""An environment brought up to its definition drops the retired copy of a host's loop.yml (#5258)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "skills/cloud-run/scripts/claude_environments.py"
spec = importlib.util.spec_from_file_location("claude_environments_5258", PATH)
assert spec and spec.loader
envs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(envs)


def test_the_retired_variable_is_removed_and_every_other_one_kept() -> None:
    config = {"environment": {envs.RETIRED_VARIABLE: "old", "OTHER": "kept"}}
    assert envs.merged(config, "true", {})["environment"] == {"OTHER": "kept"}
    assert envs.RETIRED_VARIABLE in config["environment"]  # the live config is not edited in place
