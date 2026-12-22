#!/usr/bin/env bash
# With an ignored install and a lock that differs from the base's, base_drift names apm.lock.yaml (#1512)
set -euo pipefail
uv run pytest -q gatekeeper/tests/test_approvals_base_judges.py -k ignored_install_lock_drift
