"""loop_config.py's pre-commit check of .gatekeeper.yml's `bot` lanes reads `verifier` with the gatekeeper's values
(#4683: moved from the gatekeeper's tests, which name no runner's file)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from approvals_harness import approvals


def test_the_commit_check_refuses_an_unknown_verifier_value_too() -> None:
    """loop_config.py's pre-commit check of .gatekeeper.yml reads `verifier` with the gatekeeper's values."""
    import importlib.util

    root = Path(__file__).resolve().parents[2]
    path = root / "agents" / "skills" / "orchestrating-agents" / "scripts" / "loop_config.py"
    spec = importlib.util.spec_from_file_location("bot_verifier_loop_config", path)
    assert spec is not None and spec.loader is not None
    loop_config = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = loop_config
    spec.loader.exec_module(loop_config)
    assert loop_config.BOT_VERIFIER == approvals.BOT_VERIFIER
    for value in approvals.BOT_VERIFIER:
        lane = {"paths": ["uv.lock"], "branch": "renovate/", "verifier": value}
        loop_config.validate_gatekeeper({"bot_lanes": {"r": lane}}, "p")
    with pytest.raises(
        loop_config.ConfigError,
        match=r"bot_lanes\.r\.verifier: must be one of exempt, required, tag-pin",
    ):
        loop_config.validate_gatekeeper(
            {"bot_lanes": {"r": {"paths": ["uv.lock"], "verifier": "optional"}}}, "p"
        )
    # a tag pin is proven only on a `branch` lane, as the gatekeeper's own read refuses
    with pytest.raises(
        loop_config.ConfigError, match=r"bot_lanes\.r\.verifier: is `tag-pin`, which needs `branch`"
    ):
        loop_config.validate_gatekeeper(
            {"bot_lanes": {"r": {"paths": ["uv.lock"], "verifier": "tag-pin"}}}, "p"
        )
