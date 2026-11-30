#!/bin/sh
# #3201, Before merge 1: in a scratch repo that holds only the gatekeeper's skill folder where an install puts it (no
# tools/), the packaged selector runs and prints targets: a conftest-only change prints that conftest's directory's
# test files, a uv.lock change the whole suite outside the queue; the batch command's PR-head run selects the same.
set -e
exec uv run pytest -q -p no:cacheprovider -n0 gatekeeper/tests/test_packaged_selector.py -k installed
