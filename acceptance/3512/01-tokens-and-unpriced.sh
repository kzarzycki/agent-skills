#!/bin/sh
# #3512: omnigent-telemetry keeps uncached and cache-read tokens distinct and catches unpriced sessions on any harness.
set -e
exec uv run pytest -q -p no:cacheprovider -n0 omnigent/tests/test_omnigent_telemetry.py
