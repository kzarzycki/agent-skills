#!/bin/sh
# #4702 Before merge lines 1 and 2: a passing CI `affected` job on the exact head lands; any other run is refused
# naming the job; the land tests are unchanged.
set -e
uv run pytest -q -p no:cacheprovider gatekeeper/tests -k ci_affected_record
exec uv run pytest -q -p no:cacheprovider gatekeeper/tests/test_approvals_land_record.py gatekeeper/tests/test_approvals_ci_affected_record.py
