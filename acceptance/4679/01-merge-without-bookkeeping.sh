#!/bin/sh
# #4679 Before merge line 1: a PR with no `Impl:` line, claim, `Owner:` record or issue `Session` field passes
# `check merge` when its proofs hold, `check session` is gone, and every proof still refuses as before.
set -e
uv run pytest -q -p no:cacheprovider gatekeeper/tests/test_approvals_agent_tracking_4679.py
exec uv run pytest -q -p no:cacheprovider gatekeeper/tests -k "trail or outside or agree_on_a_head"
