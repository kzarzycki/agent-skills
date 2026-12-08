from __future__ import annotations

import pytest

from engineering.tests.e2e.live_contract import exercise_loop_line

pytestmark = pytest.mark.live_agent


def test_agy_loads_engineering_loop_by_the_agents_md_line() -> None:
    """agy reads skills from `.agents/skills/` as Codex does; this also shows whether it reads AGENTS.md (#3764)."""
    exercise_loop_line("agy")
