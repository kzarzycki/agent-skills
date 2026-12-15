#!/bin/sh
# #4238 Before merge line 3: heavy_run_guard respects `Engineering loop: off`, and push_merge_guard lets a branch with
# no open PR into the base through while still refusing a clean base merge on a PR branch.
set -e
exec uv run pytest -q -p no:cacheprovider engineering/tests/test_heavy_run_guard.py \
  engineering/tests/test_heavy_run_guard_loop_config.py engineering/tests/test_push_merge_guard.py \
  engineering/tests/test_push_guard_scope.py
