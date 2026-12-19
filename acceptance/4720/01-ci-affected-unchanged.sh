#!/bin/sh
# #4720 Before merge lines 1 and 2: CI's affected run is refused when the PR changes the workflow, the gatekeeper
# scripts or the selector, and lands when it leaves them; the existing land tests still pass.
set -e
uv run pytest -q -p no:cacheprovider gatekeeper/tests -k ci_affected_record
exec uv run pytest -q -p no:cacheprovider gatekeeper/tests -k land
