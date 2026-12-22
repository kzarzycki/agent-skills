#!/bin/sh
# #4239: the gatekeeper runs heavy steps behind a command prefix the machine names. Since #4757 that prefix is
# GATEKEEPER_RUN_PREFIX and the queue is resources' heavy: each gate step and the affected tests run behind the prefix,
# unset or blank runs them bare, and two gates behind heavy share one slot.
set -e
uv run pytest -q -p no:cacheprovider -n0 gatekeeper/tests/test_approvals_gate_steps.py \
  gatekeeper/tests/test_approvals_affected_tests.py -k run_prefix
uv run pytest -q -p no:cacheprovider -n0 resources/tests/test_heavy.py resources/tests/test_heavy_gatekeeper_e2e.py
