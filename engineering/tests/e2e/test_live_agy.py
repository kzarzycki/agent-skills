from __future__ import annotations

import pytest

from engineering.tests.e2e.live_contract import LOOP_LINE_TIMEOUT, exercise_loop_line

pytestmark = pytest.mark.live_agent


@pytest.mark.timeout(LOOP_LINE_TIMEOUT)  # two probes, each up to LOOP_PROBE_SECONDS
def test_agy_loads_engineering_loop_by_the_agents_md_line() -> None:
    """agy reads skills from `.agents/skills/` as Codex does; this also shows whether it reads AGENTS.md (#3764).

    agy keeps the user's HOME, unlike the Claude Code and Codex probes: its login lives there, and with a throwaway
    HOME it prints an OAuth URL and waits. It runs with `--mode plan --sandbox` instead of skipping permissions:
    plan mode makes no edit and runs no workflow, and the sandbox keeps its commands off the host, so the logged-in
    probe reads the fixture's files without changing the host or the user's own configuration."""
    exercise_loop_line("agy")
