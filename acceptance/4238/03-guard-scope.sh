#!/bin/sh
# #4238 Before merge line 3: the heavy-run guard's own switch (cloud_run_guard since #4758, which acts with the loop
# off and stops on its `guard: off`), and push_merge_guard lets a branch with no open PR into the base through while
# still refusing a clean base merge on a PR branch.
set -e
exec uv run pytest -q -p no:cacheprovider cloud-run/tests/test_cloud_run_guard.py \
  cloud-run/tests/test_cloud_run_guard_settings.py guards/tests/test_push_merge_guard.py \
  guards/tests/test_push_guard_scope.py
