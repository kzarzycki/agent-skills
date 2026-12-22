#!/usr/bin/env bash
set -euo pipefail
uv run pytest -q gatekeeper/tests/test_approvals_kin_3618.py gatekeeper/tests/test_approvals_same_family.py gatekeeper/tests/test_approvals_verifier_route.py
