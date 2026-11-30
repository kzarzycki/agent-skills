#!/bin/sh
# #3201, Before merge 3: this repo's selections are unchanged: the selector's existing tests pass against the packaged
# copy, with the rules read from gatekeeper.md, and the rules there are the selector's former constants.
set -e
exec uv run pytest -q -p no:cacheprovider -n0 \
  tests/test_affected_tests.py tests/test_affected_tests_floor.py tests/test_cross_change_tests.py \
  tests/test_pre_queue_run.py tests/test_own_migration.py tests/test_env_reads.py tests/test_check_fast_selection.py \
  "gatekeeper/tests/test_packaged_selector.py::test_this_repos_rules_are_the_selectors_former_constants"
