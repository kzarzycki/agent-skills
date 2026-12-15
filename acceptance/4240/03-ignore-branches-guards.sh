#!/bin/sh
# #4240 Before merge line 3: heavy_run_guard respects `loop.ignore_branches` on the active git branch (with PyYAML and
# its stdlib reader, every layer, a linked worktree, the hook as Claude Code runs it) while guarding every other
# branch; push_merge_guard skips an ignored branch (git's hook through pre-commit and the Claude hook), and the hold
# and secret guards stay on.
set -e
exec uv run pytest -q -p no:cacheprovider engineering/tests/test_heavy_run_guard_loop_config.py \
  engineering/tests/test_heavy_run_guard.py engineering/tests/test_push_guard_scope.py
