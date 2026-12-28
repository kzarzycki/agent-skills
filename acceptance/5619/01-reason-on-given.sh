#!/bin/sh
# #5619 Before merge line 1: a spec, plan and merge approval shows --reason under Given:, and reads as before without it.
set -e
exec uv run pytest -q -p no:cacheprovider gatekeeper/tests/test_approvals_reason.py
