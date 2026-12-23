#!/bin/sh
# #3745: a `checks.steps` step its `select` doesn't pick for the head gets a skip record, keyed by the tree, the merge
# base and the setting, which `local-ci`, `gate-record` and `land` count as its pass while that key holds.
set -e
exec uv run pytest -q -p no:cacheprovider -n0 gatekeeper/tests/test_approvals_gate_step_select.py
