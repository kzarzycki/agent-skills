#!/bin/sh
# #5665 Before merge line 1: batch-run in a shallow clone proves a PR forked more than 50 commits back.
set -e
exec uv run pytest -q -p no:cacheprovider gatekeeper/tests/ -k batch_run
