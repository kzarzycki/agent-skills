#!/usr/bin/env bash
# A tracked copy of the scripts that the PR adds is still reported (#1512)
set -euo pipefail
uv run pytest -q gatekeeper/tests/test_approvals_base_judges.py
