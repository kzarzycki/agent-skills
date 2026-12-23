#!/bin/sh
# #4679 Before merge line 4: gatekeeper tracks no sessions or roles. The one match left is the deny list's
# session-link allowance (denylist.SESSION_LINK, read by issue_lint.py too), which #4683 renames.
# POSIX grep, not rg, and its exit read apart from the filter's: a search that cannot run fails, never passes.
root=$(git rev-parse --show-toplevel) || exit 1
scripts="$root/gatekeeper/skills/gatekeeper/scripts"
[ -d "$scripts" ] || { echo "no $scripts to search" >&2; exit 1; }
matches=$(grep -rnIE --exclude-dir=__pycache__ "SESSION_LINK|Handover|AGENT_ROLE|Assigned:" "$scripts")
status=$?
if [ "$status" -gt 1 ]; then
  echo "grep could not search $scripts (exit $status)" >&2
  exit 1
fi
found=$(printf '%s\n' "$matches" | grep -v -e '/denylist.py:' -e 'denylist\.SESSION_LINK')
if [ -n "$found" ]; then
  echo "$found"
  exit 1
fi
echo "gatekeeper scripts name no session link, handover, agent role or claim record"
