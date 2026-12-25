#!/usr/bin/env bash
# #5011 Before merge line 2: an own-harness start without Omnigent prints the brief's path and the model, and starts no process.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
exec uv run pytest -q -p no:cacheprovider engineering/tests/test_agents_cli.py -k "own_harness_start"
