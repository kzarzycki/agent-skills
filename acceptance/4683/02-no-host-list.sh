#!/bin/sh
# #4683 Before merge line 2: gatekeeper reads no host list and runs no other skill's script.
# POSIX grep, not rg, and its exit read apart: a search that cannot run fails, never passes.
root=$(git rev-parse --show-toplevel) || exit 1
skills="$root/gatekeeper/skills"
[ -d "$skills" ] || { echo "no $skills to search" >&2; exit 1; }
found=$(grep -rniE --exclude-dir=__pycache__ "omnigent|LOOP_HOSTS_JSON|agent_script|host_rows" "$skills")
status=$?
if [ "$status" -gt 1 ]; then
  echo "grep could not search $skills (exit $status)" >&2
  exit 1
fi
if [ -n "$found" ]; then
  printf '%s\n' "$found"
  exit 1
fi
echo "gatekeeper/skills names no host list, runner script or Omnigent"
