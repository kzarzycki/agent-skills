#!/bin/sh
# #5628: a bypassPermissions starter's agy-cloud child is created with no permission_mode on POST /v1/sessions.
cd "$(git rev-parse --show-toplevel)" || exit 1
exec uv run pytest -q omnigent/tests/test_omnigent_cloud_mode.py -k agy_cloud
