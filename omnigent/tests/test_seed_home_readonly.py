"""The home every omnigent test shares is read-only: a write under it fails loudly, so one test's loop.yml or trust file
never reaches the next (#2838, #3872, #4748)."""

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file modes")


def test_a_write_under_the_shared_home_fails() -> None:
    home = Path.home()
    for target in (home / ".agents", home / ".codex/config.toml", home / ".claude/new.json"):
        with pytest.raises(PermissionError):
            if target.suffix:
                target.write_text("x")
            else:
                target.mkdir()


def test_the_shared_home_holds_the_harness_efforts() -> None:
    assert 'model_reasoning_effort = "medium"' in (Path.home() / ".codex/config.toml").read_text()
    assert '"effortLevel": "high"' in (Path.home() / ".claude/settings.json").read_text()
