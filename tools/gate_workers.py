"""A pytest plugin (`-p tools.gate_workers`) setting the worker count `-n auto` takes: the gate's GATE_JOBS when set
(the resources package's queue exports it, the cores over the host's slots), else the cores free when the run starts
(engineering-loop's references/long-runs.md, Heavy runs queue), never every core, since other
leads' runs on the host hold the rest. A Claude cloud session's VM is the run's alone, so there it takes every core: the
load is only what the session itself just ran (#1081). `mise run test` and `mise run test-slow` load it with `-n auto` unless
GATE_TEST_PARALLEL=0.
A plugin rather than a root conftest.py, since tests import their own folder's conftest by that name."""

from __future__ import annotations

import os

import pytest


def free_cores() -> int:
    """The cores this process may use less the host's 1-minute load, at least 1; every one in a Claude cloud session."""
    cores = os.process_cpu_count() or 1
    if os.environ.get("CLAUDE_CODE_REMOTE") == "true":
        return cores
    try:
        load = os.getloadavg()[0]
    except OSError:  # a host that doesn't say its load
        load = 0.0
    return max(1, cores - int(load))


# tryfirst: a `-p` plugin registers before pytest-xdist, whose own hook would otherwise answer first
@pytest.hookimpl(tryfirst=True)
def pytest_xdist_auto_num_workers(config: pytest.Config) -> int:
    jobs = os.environ.get("GATE_JOBS", "")
    return int(jobs) if jobs.isdigit() and int(jobs) > 0 else free_cores()
