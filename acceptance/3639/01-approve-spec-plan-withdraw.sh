#!/usr/bin/env bash
set -euo pipefail
uv run pytest -q gatekeeper/tests/test_approvals_withdraw_spec_3639.py
