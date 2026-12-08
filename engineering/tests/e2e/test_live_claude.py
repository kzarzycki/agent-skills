from __future__ import annotations

import pytest

from engineering.tests.e2e.live_contract import exercise_live_agent, exercise_loop_line

pytestmark = pytest.mark.live_agent


def test_claude_engineering_pack_conformance() -> None:
    exercise_live_agent("claude")


def test_claude_loads_engineering_loop_by_the_agents_md_line() -> None:
    exercise_loop_line("claude")
