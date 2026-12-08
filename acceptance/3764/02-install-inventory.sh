#!/bin/sh
# #3764: an install for claude, codex and antigravity, and one for antigravity alone, deploy the full skill inventory
# to `.claude/skills/` and `.agents/skills/` (CI `engineering-discovery`). Needs apm from mise, no login.
set -e
exec mise exec -- uv run pytest -q -p no:cacheprovider -n0 -m 'slow and not live_agent' \
  engineering/tests/e2e/test_static_discovery.py
