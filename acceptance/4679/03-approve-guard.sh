#!/bin/sh
# #4679 Before merge line 3: with AGENT_ROLE=worker (or verifier, land) guards-hooks' approve_guard.py refuses
# `gatekeeper.py approve`; an unset role passes. Runs the hook through its hooks-claude.json command.
exec uv run pytest -q -p no:cacheprovider guards/tests/test_approve_guard.py guards/tests/test_hook_fail_open.py
