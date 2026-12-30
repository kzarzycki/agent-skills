#!/bin/sh
# #5733: the cloud preamble puts the gh_quota.py counts tally in the final message or report file and forbids it in
# GitHub comments and reviews (omnigent/tests/test_cloud_gh_quota.py).
set -eu
cd "$(git rev-parse --show-toplevel)"
exec uv run pytest omnigent/tests/ -q -k quota
