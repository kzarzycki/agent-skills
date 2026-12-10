#!/bin/sh
# #4087: `durations --check` judges only the fast suite: a test the durations log names `budget-exempt` (this repo's
# `slow` tests, through tools/test_map_plugin.py) is over neither budget, with or without `--tests`, and a fast test
# over `timeouts.test_budget` still fails it, run through `durations --record` and `--check` on a fixture log.
set -e
uv run pytest -q -p no:cacheprovider -n0 gatekeeper/tests/test_durations_budget.py
