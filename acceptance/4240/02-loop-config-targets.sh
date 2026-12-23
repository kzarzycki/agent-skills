#!/bin/sh
# #4240 Before merge line 2: `loop_config.py check` validates .gatekeeper.yml's `targets:` and .agents/loop(.local).yml's
# `loop.ignore_branches`, rejecting unknown keys.
set -e
exec uv run pytest -q -p no:cacheprovider omnigent/tests/test_loop_config_targets.py omnigent/tests/test_loop_config.py
