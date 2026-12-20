#!/bin/sh
# #4755 Before merge lines 4 and 5 (PR 1 of 2): policy.md's key table and every-setting list name the new keys, the
# gatekeeper and the pre-commit check read each old spelling as its new key, and this repo's converted configs pass
# both. Line 1's refusals and line 2's layer test land with PR 2, which deletes the old-key reading.
set -e
uv run pytest -q -p no:cacheprovider gatekeeper/tests/test_approvals_setup_groups.py \
  gatekeeper/tests/test_approvals_config_split_4755.py gatekeeper/tests/test_gatekeeper_yml.py
exec uv run -q --script omnigent/skills/omnigent-agents/scripts/loop_config.py check
