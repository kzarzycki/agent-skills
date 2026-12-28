#!/usr/bin/env bash
# A failed tag-pin proof names its condition on stderr, and pass/fail is unchanged.
set -euo pipefail
uv run pytest -q gatekeeper/tests/test_approvals_tag_pin_diagnostics_5650.py \
  gatekeeper/tests/test_approvals_pack_lock_indirect_5626.py \
  gatekeeper/tests/test_approvals_tag_pin_subset_5479.py \
  gatekeeper/tests/test_approvals_tag_pin_explicit_waive_5639.py
