#!/bin/sh
# #3514: omnigent-telemetry --activities classifies calls, separates active/wait/idle time and
# uncached/cache-read tokens, caches items, fires activity flags, and renders zero-JS HTML.
set -e
exec uv run pytest -q -p no:cacheprovider -n0 omnigent/tests/test_activity_telemetry.py omnigent/tests/test_omnigent_telemetry.py
