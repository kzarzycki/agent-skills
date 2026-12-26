#!/usr/bin/env bash
set -euo pipefail

# Acceptance check for #3623: replaying a reverted main commit via rebase --onto returns None from catch_up.
uv run pytest -q gatekeeper/tests/test_approvals_catch_up.py
