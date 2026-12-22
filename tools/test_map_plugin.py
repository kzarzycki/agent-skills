"""A pytest plugin (pyproject's `addopts = "-p tools.test_map_plugin"`) that keeps the nightly's test map
(tools/affected_tests.py) whole and naming its tests (#1609).

- The outer run's PYTEST_ADDOPTS stays with it: while a test runs, it is out of the environment, so a pytest the test
  starts as a subprocess runs with its own options only. It is back between tests, so pytest-xdist's workers, which
  read it when they start, get it. The nightly passes `--cov ... --cov-append` there; a nested
  pytest that inherited them combined the outer run's per-process coverage files and erased them, and every later
  test errored with `no such table: context`.
- A subprocess a test starts is measured under that test. coverage's `patch = ["subprocess"]` hands a child the
  parent's configuration, serialized once at start (COVERAGE_PROCESS_CONFIG, base64 JSON), whose static `context` is
  empty, so every line a test reached only through a subprocess (most of `approvals.py`) carried no test and sent the
  selector to the name match. While a test runs, that configuration names the test as its context instead. A
  configuration this can't read is left as it is: the child is then measured as before.
- A test the run skips leaves no context, so with SKIPPED set (the nightly sets it to `.test-map/skipped`) each skipped
  test's node id goes there, one per line, and the selector runs those beside the map's tests.
- With FAILED set (the nightly sets it to `.test-map/failed`) each failed test's node id goes there, one per line, so
  tools/test_map_check.py drops it from the map and the map is of the tests that passed (#1400).
- With TEST_DURATIONS set (the nightly sets it to `.test-map/durations.log`) each test phase's time is appended as one
  `--durations=0` line, across the nightly's several pytest runs; `gatekeeper.py durations --record` turns the file
  into the durations file `shards --durations` and `affected-tests`' estimate read (#2445). Each `slow`-marked test also
  gets a `budget-exempt <node id>` line, so `durations --check` judges only the fast suite against `timeouts.test_budget`
  and `timeouts.file_budget`: `slow` is this repo's mark for a test allowed to be slow, which the gatekeeper does not know
  (#4087).
"""

from __future__ import annotations

import base64
import json
import os

import pytest

CONFIG = "COVERAGE_PROCESS_CONFIG"
SKIPPED = "TEST_MAP_SKIPPED"
DURATIONS = "TEST_DURATIONS"
FAILED = "TEST_MAP_FAILED"
EXEMPT = "slow"  # the mark whose tests the durations budgets exempt (#4087)


def with_context(serialized: str, context: str) -> str | None:
    """`serialized` (a CoverageConfig.serialize() string) with its static context set to `context`; None if unreadable."""
    try:
        data = json.loads(base64.b64decode(serialized.encode()).decode())
    except ValueError:
        return None
    if not isinstance(data, dict) or "context" not in data:
        return None
    data["context"] = context
    return base64.b64encode(json.dumps(data).encode()).decode()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: pytest.Item | None):
    addopts = os.environ.pop("PYTEST_ADDOPTS", None)
    before = os.environ.get(CONFIG)
    # `|run`: the phase pytest-cov's own test contexts carry, so the selector reads both alike
    named = with_context(before, f"{item.nodeid}|run") if before else None
    if named is not None:
        os.environ[CONFIG] = named
    try:
        return (yield)
    finally:
        if named is not None and before is not None:
            os.environ[CONFIG] = before
        if addopts is not None:
            os.environ["PYTEST_ADDOPTS"] = addopts


def pytest_runtest_setup(item: pytest.Item) -> None:
    if item.get_closest_marker(EXEMPT) and (path := os.environ.get(DURATIONS)):
        with open(path, "a") as out:
            out.write(f"budget-exempt {item.nodeid}\n")


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.skipped and (path := os.environ.get(SKIPPED)):
        with open(path, "a") as out:
            out.write(f"{report.nodeid}\n")
    if getattr(report, "failed", False) and (
        path := os.environ.get(FAILED)
    ):  # a failed setup, call or teardown: the test is no map entry
        with open(path, "a") as out:
            out.write(f"{report.nodeid}\n")
    if path := os.environ.get(DURATIONS):
        with open(path, "a") as out:
            out.write(
                f"{getattr(report, 'duration', 0.0):.3f}s {getattr(report, 'when', 'call')} {report.nodeid}\n"
            )
