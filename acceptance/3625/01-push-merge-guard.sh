#!/usr/bin/env bash
set -euo pipefail

# Acceptance check for #3625: forced base refspecs, --recurse-submodules fetch/pull,
# and checkout of a diverged local main are covered and pass in test_push_merge_guard.py.
uv run pytest -q guards/tests/test_push_merge_guard.py
