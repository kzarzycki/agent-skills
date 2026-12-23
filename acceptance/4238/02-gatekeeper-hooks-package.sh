#!/bin/sh
# #4238 Before merge line 2: guards-hooks (gatekeeper-hooks until #4756) says target: claude and depends on guards (not the reverse), installs
# on a two-target project with each apm a consumer runs, fails open on a missing script and survives the upgrade.
set -e
exec uv run pytest -q -p no:cacheprovider engineering/tests/test_two_target_install.py guards/tests/test_hook_fail_open.py \
  guards/tests/test_hook_move_upgrade.py tests/test_packages.py tests/capability_pack/test_release.py
