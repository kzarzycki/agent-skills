from __future__ import annotations

import pytest

from engineering.tests.e2e.live_contract import (
    DISCOVERY_TIMEOUT,
    LOOP_LINE_TIMEOUT,
    exercise_live_agent,
    exercise_loop_line,
)

pytestmark = pytest.mark.live_agent


@pytest.mark.timeout(DISCOVERY_TIMEOUT)  # a probe per skill, each up to PROBE_SECONDS
def test_claude_engineering_pack_conformance() -> None:
    exercise_live_agent("claude")


@pytest.mark.timeout(LOOP_LINE_TIMEOUT)  # two probes, each up to LOOP_PROBE_SECONDS
def test_claude_loads_engineering_loop_by_the_agents_md_line() -> None:
    exercise_loop_line("claude")
