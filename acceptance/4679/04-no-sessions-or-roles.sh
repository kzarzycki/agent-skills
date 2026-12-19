#!/bin/sh
# #4679 Before merge line 4: gatekeeper tracks no sessions or roles. The one match left is the deny list's
# session-link allowance (denylist.SESSION_LINK, read by issue_lint.py too), which #4683 renames.
root=$(git rev-parse --show-toplevel)
found=$(rg -n "SESSION_LINK|Handover|AGENT_ROLE|Assigned:" "$root/gatekeeper/skills/gatekeeper/scripts" \
  | grep -v -e '/denylist.py:' -e 'denylist\.SESSION_LINK')
if [ -n "$found" ]; then
  echo "$found"
  exit 1
fi
echo "gatekeeper scripts name no session link, handover, agent role or claim record"
