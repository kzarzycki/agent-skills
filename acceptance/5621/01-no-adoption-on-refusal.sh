#!/bin/sh
# #5621: `start` briefs no session after a refused create (503 at capacity, 500, 4xx) and still briefs the one a
# create that failed in transit (timeout, 502, 504) made.
set -e
exec uv run pytest -q -p no:cacheprovider \
  omnigent/tests/test_omnigent_start_refused_5621.py
