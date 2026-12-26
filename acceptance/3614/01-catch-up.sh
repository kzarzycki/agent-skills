#!/bin/sh
# #3614 Before merge lines 1 to 3: stacked PR rebase after dependency squash-landing carries its
# verdict through catch_up; edited, added, conflicting-skip, empty, unlanded or non-absorbed drops
# return None; existing catch-up and merge-refusal tests stay green.
set -e
exec uv run pytest -q -p no:cacheprovider gatekeeper/tests/test_approvals_catch_up.py gatekeeper/tests/test_approvals_catch_up_merges.py
