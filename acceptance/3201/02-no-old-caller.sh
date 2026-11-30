#!/bin/sh
# #3201, Before merge 2: no caller of the former copies under tools/ is left outside changelogs, and `check-affected`
# and `test-batch` call the packaged path. The old paths are built from parts, so this file is no match of its own.
set -e
old=tools/
if git grep -n "${old}affected_tests\|${old}cross_change_tests" -- ':!*CHANGELOG.md' ':!*/changelog.d/*'; then
  echo "error: a caller of ${old}affected_tests or ${old}cross_change_tests is left" >&2
  exit 1
fi
test ! -e "${old}affected_tests.py" && test ! -e "${old}cross_change_tests.py"
grep -q '^GATE_IN_QUEUE=1 CROSS_CHANGE_PR_HEAD=1 mise run test-batch"""$' mise.toml
grep -q 'uv run python gatekeeper/skills/gatekeeper/scripts/cross_change_tests.py ' mise.toml
