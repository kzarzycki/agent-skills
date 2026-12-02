#!/bin/sh
# #1252: verifier-metrics counts a period's finding resolutions, INVALID share, reverts after a satisfied verdict and
# passes per landed PR per verifier family and tier, on recorded API responses.
set -e
exec uv run pytest -q -p no:cacheprovider -n0 gatekeeper/tests/test_verifier_metrics.py
