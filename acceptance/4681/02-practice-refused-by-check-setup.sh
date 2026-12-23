#!/bin/sh
# #4681 Before merge line 2: a .gatekeeper.yml with `practice:` is refused by `check setup`, naming .agents/loop.yml
# (gatekeeper/tests' new test), `loop_config.py check` holds `workflow.stage_skills` and the PBT contract, and
# gatekeeper.py names neither the stage skills nor `practice` beyond that refusal's lines (its GONE entry and its issue).
# POSIX grep, its exit read apart from the filter's: a search that cannot run fails, never passes.
root=$(git rev-parse --show-toplevel) || exit 1
script="$root/gatekeeper/skills/gatekeeper/scripts/gatekeeper.py"
[ -f "$script" ] || { echo "no $script to search" >&2; exit 1; }
found=$(grep -nE 'stage_skills|practice' "$script")
status=$?
if [ "$status" -gt 1 ]; then
  echo "grep could not search $script (exit $status)" >&2
  exit 1
fi
left=$(printf '%s\n' "$found" | grep -vE '^[0-9]+:    "practice": \{$|^[0-9]+:        "": "the loop.s stage skills moved to `\.agents/loop\.yml` `workflow\.stage_skills`|^[0-9]+:    \("practice", ""\): 4681,$' | grep .)
if [ -n "$left" ]; then
  echo "$left"
  exit 1
fi
cd "$root" || exit 1
exec uv run pytest -q -p no:cacheprovider gatekeeper/tests/test_approvals_practice_moved_4681.py \
  omnigent/tests/test_loop_config_stage_skills.py
