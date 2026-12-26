"""A cloud session is told to wait on its verifier pass with no stall limit, and only on that run (#5301)."""

from __future__ import annotations

import pytest
from test_omnigent_agent import omnigent_agent

ADD = "add `--stall 0` for a `cloud_verifier.py verify` run"


@pytest.mark.parametrize("preamble", ["PREAMBLE", "PR_PREAMBLE", "LEAD_PREAMBLE"])
def test_the_cloud_preamble_exempts_the_verifier_run_from_the_stall_limit(preamble: str) -> None:
    text = omnigent_agent.cloud_preamble(getattr(omnigent_agent, preamble), 7)
    assert ADD in text
    assert ADD not in getattr(omnigent_agent, preamble)  # a host brief is unchanged


def test_the_cloud_nudges_carry_it_and_the_host_nudge_does_not() -> None:
    for nudge in (omnigent_agent.CLOUD_NUDGE, omnigent_agent.PR_NUDGE, omnigent_agent.HELD_NUDGE):
        assert ADD in nudge
    assert ADD not in omnigent_agent.NUDGE
