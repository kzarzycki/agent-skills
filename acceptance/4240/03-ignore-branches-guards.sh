#!/bin/sh
# #4240 Before merge line 3: the heavy-run guard (cloud_run_guard since #4758, settings in cloud-run.yml) and
# push_merge_guard (guards.yml) respect `ignore_branches` on the active git branch while guarding every other branch,
# and the hold and secret guards stay on.
set -e
exec uv run pytest -q -p no:cacheprovider cloud-run/tests/test_cloud_run_guard_settings.py \
  cloud-run/tests/test_cloud_run_guard.py guards/tests/test_push_guard_scope.py
