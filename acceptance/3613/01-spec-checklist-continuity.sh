#!/usr/bin/env bash
set -euo pipefail
uv run pytest -q -p no:cacheprovider \
  gatekeeper/tests/test_approvals_spec_checklist_3613.py \
  gatekeeper/tests/test_approvals_spec_paths.py
uv run pytest -q -p no:cacheprovider gatekeeper/tests/test_approvals.py -k "spec or stale_label"
