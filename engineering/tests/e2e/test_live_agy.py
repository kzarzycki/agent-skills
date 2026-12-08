from __future__ import annotations

import pytest

from engineering.tests.e2e.live_contract import LOOP_LINE_TIMEOUT, exercise_loop_line

pytestmark = pytest.mark.live_agent


@pytest.mark.timeout(LOOP_LINE_TIMEOUT)  # two probes, each up to LOOP_PROBE_SECONDS
def test_agy_loads_engineering_loop_by_the_agents_md_line() -> None:
    """agy reads skills from `.agents/skills/` as Codex does; this also shows whether it reads AGENTS.md (#3764).

    agy keeps the user's HOME, unlike the Codex probe: its login lives there, and with a throwaway HOME, even one
    holding copies of its OAuth files, it waits for a login. It runs with `--mode auto --sandbox` instead of skipping
    permissions. On agy 1.5.26 that mode refuses writes under HOME (file tool and shell alike) but allows them in the
    system temp dir, where the fixture lives; plan mode denied the probe's first `ls` and ended the turn early."""
    exercise_loop_line("agy")
