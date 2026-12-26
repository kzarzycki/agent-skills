#!/usr/bin/env bash
# #5011 Before merge line 1: the same config, invoker and role give the same harness, model and brief on both backends.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
exec uv run pytest -q -p no:cacheprovider engineering/tests/test_agents_cli.py -k "same_harness_model_and_brief"
