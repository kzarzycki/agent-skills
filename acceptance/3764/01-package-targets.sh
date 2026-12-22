#!/bin/sh
# #3764: every package that ships skills lists `antigravity` (APM's name, not `agy`) in its `targets:`.
set -e
exec uv run pytest -q -p no:cacheprovider -n0 tests/test_packages.py -k 'antigravity or skill_packages or both_formats'
