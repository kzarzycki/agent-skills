#!/usr/bin/env bash
set -euo pipefail
uv run pytest -q gatekeeper/tests/test_approvals_local_ci_3620.py
