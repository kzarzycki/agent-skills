#!/bin/sh
# #4757 Before merge line 2: with resources not installed and no prefix set, `local-ci --record` runs and records with
# no wait; the gatekeeper's suite passes.
set -e
exec uv run pytest -q -p no:cacheprovider gatekeeper/
