"""omnigent_agent.py: a cloud run's brief sends the record tooling to the checkout or the pack clone, never a copy
preinstalled in the VM's environment, whose older ref namespace loses a gate record (#4329)."""

from __future__ import annotations

from test_omnigent_agent import omnigent_agent  # noqa: F401


def test_the_run_brief_names_where_record_tooling_comes_from() -> None:
    brief = omnigent_agent.cloud_run_brief("mise run gate", "main", "a" * 40)
    assert "never a copy preinstalled in the VM's environment or image" in brief
    for tool in ("gatekeeper.py", "approvals.py", "local-ci", "gate-record"):
        assert tool in brief


def test_the_command_still_runs_as_written() -> None:
    brief = omnigent_agent.cloud_run_brief("mise run gate", "main", "a" * 40)
    assert "```sh\nmise run gate\n```" in brief
    assert brief.index("mise run gate") < brief.index("never a copy preinstalled")
    assert brief.index("never a copy preinstalled") < brief.index("EXIT: <n>")
