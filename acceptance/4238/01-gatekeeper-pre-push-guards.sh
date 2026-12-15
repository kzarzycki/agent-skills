#!/bin/sh
# #4238 Before merge line 1: gatekeeper keeps zero dependencies, and its stdlib push_merge_guard.py and hold_guard.py
# run as git's pre-push hook (--git-pre-push, through the real pre-commit) in a clean clone and a linked worktree.
set -e
exec uv run pytest -q -p no:cacheprovider engineering/tests/test_git_pre_push.py engineering/tests/test_push_merge_guard.py \
  engineering/tests/test_hold_guard.py engineering/tests/test_push_guard_scope.py
