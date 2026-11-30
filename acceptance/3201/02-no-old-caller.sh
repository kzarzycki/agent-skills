#!/bin/sh
# #3201, Before merge 2: no caller of the former tools/ copies is left outside changelogs, and `check-affected` and
# `test-batch` call the packaged path.
set -e
if git grep -n 'tools/affected_tests\|tools/cross_change_tests' -- ':!*CHANGELOG.md' ':!*/changelog.d/*'; then
  echo 'error: a caller of tools/affected_tests or tools/cross_change_tests is left' >&2
  exit 1
fi
test ! -e tools/affected_tests.py && test ! -e tools/cross_change_tests.py
grep -q '^GATE_IN_QUEUE=1 CROSS_CHANGE_PR_HEAD=1 mise run test-batch"""$' mise.toml
grep -q 'uv run python gatekeeper/skills/gatekeeper/scripts/cross_change_tests.py ' mise.toml
