#!/bin/sh
# #3615 Before merge lines 1 to 3: chained base-merge-and-push Bash commands are refused unless
# conflicted, non-base, on main, excluded (--ff-only/--rebase/--abort/--quit), or bypassed with
# LOOP_MERGE_MAIN, and existing push_merge_guard tests remain green.
set -e
exec uv run pytest -q -p no:cacheprovider engineering/tests/test_push_merge_guard.py
