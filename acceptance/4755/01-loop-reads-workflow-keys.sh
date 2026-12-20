#!/bin/sh
# #4755 Before merge line 3: loop.py reads the workflow keys from .agents/loop.yml (the policy's legacy keys only where
# the loop config leaves one unset), and the supervisor hands `workflow.stalled_after_hours` to `check stalled`.
set -e
uv run pytest -q -p no:cacheprovider loop/tests/test_loop_workflow_4755.py loop/tests/test_loop_session_field.py
exec uv run pytest -q -p no:cacheprovider omnigent/tests/test_loop_config_split_4755.py
