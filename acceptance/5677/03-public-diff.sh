#!/bin/sh
# #5677 Before merge line 4: the skills hold no session id, private host, local path or private artifact link.
# Private names can't be listed here without publishing them, so the verifier reads the diff for those.
set -e
files="engineering/skills/ux-design engineering/skills/prototype engineering/overlays/skills/prototype engineering/changelog.d/5677.md engineering/tests/test_prototype_board.py"
if grep -rnE '[0-9a-f]{32}|\.ts\.net|/home/|/Users/|/tmp/|claude\.ai/artifact/' $files; then
  echo 'private-looking text above' >&2
  exit 1
fi
