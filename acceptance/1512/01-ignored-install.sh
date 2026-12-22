#!/usr/bin/env bash
# In a checkout with an ignored install and the base's lock, base_drift returns [] (#1512)
set -euo pipefail
uv run pytest -q gatekeeper/tests/test_approvals_base_judges.py -k ignored_install
