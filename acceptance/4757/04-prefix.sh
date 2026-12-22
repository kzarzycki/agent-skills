#!/bin/sh
# #4757 Before merge line 4: agent-limits exports GATEKEEPER_RUN_PREFIX naming heavy only when `queue` is set.
set -e
exec uv run pytest -q -p no:cacheprovider resources/ -k prefix
