#!/bin/sh
# #4680 Before merge line 1: gatekeeper reads no host list. Narrowed by the lead to the Omnigent move: the gatekeeper
# neither reads LOOP_HOSTS_JSON's file or Omnigent's server config, nor checks host rows, nor runs `hosts --json`,
# `match-hosts` or `gate-host`: its host_rows asks omnigent-agents' `host-rows`. The issue's own check
# (`! rg -n -i "omnigent|LOOP_HOSTS_JSON|gate-host" gatekeeper/skills`) waits on the slot/heavy story (the admission
# code reading LOOP_HOSTS_JSON and OMNIGENT_SERVER, left alone here) and #4682 (land's own-pr/reap spawn).
# POSIX grep, its exit read apart from the filter's: a search that cannot run fails, never passes.
root=$(git rev-parse --show-toplevel) || exit 1
scripts="$root/gatekeeper/skills/gatekeeper/scripts"
[ -d "$scripts" ] || { echo "no $scripts to search" >&2; exit 1; }
matches=$(grep -rnIE --exclude-dir=__pycache__ 'omnigent_config|"hosts", *"--json"|gate-host|def match_hosts|def placed_gate|Path\(supplied\)' "$scripts/gatekeeper.py")
status=$?
if [ "$status" -gt 1 ]; then
  echo "grep could not search $scripts (exit $status)" >&2
  exit 1
fi
if [ -n "$matches" ]; then
  echo "$matches"
  exit 1
fi
echo "gatekeeper reads and checks no host rows, matches no hosts and places no gate: omnigent-agents' host-rows does"
