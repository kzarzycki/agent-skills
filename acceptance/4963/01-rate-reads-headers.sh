#!/bin/sh
# #4963: with headers saying 0 left and `rate_limit` saying 4746 left, `gh_quota.py rate` reports 0 left.
set -e
exec uv run pytest -q -p no:cacheprovider -n0 github/tests/test_gh_quota.py -k test_rate_reads_the_headers
