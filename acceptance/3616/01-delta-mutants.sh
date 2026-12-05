#!/bin/sh
# #3616 Before merge lines 1 to 3: check_mutants allows reproduced findings (Caught by:
# repro|test|acceptance|proof) with an unlisted Mutant: line on delta passes, still refuses
# un-reproduced mutation/review/fenced/unsourced survivors, and keeps existing delta-mutant tests green.
set -e
exec uv run pytest -q -p no:cacheprovider gatekeeper/tests/test_approvals_delta_mutants.py
