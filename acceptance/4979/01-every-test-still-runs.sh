#!/usr/bin/env bash
# Every test of the split approvals modules and the intake dispatcher properties runs and passes.
set -euo pipefail
uv run pytest -q -p no:cacheprovider \
  gatekeeper/tests/test_approvals*.py chief-of-staff/tests/test_intake_dispatcher_properties.py
