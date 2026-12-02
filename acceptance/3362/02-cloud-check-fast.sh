#!/bin/sh
# acceptance: live
# #3362: `mise run check-fast` passes in a Claude cloud session on a pushed head, whose mise has no ubi backend.
# The cloud session runs the environment's stored setup script, not the branch's, so this passes on a branch only
# once that copy installs vendir at the github backend's path. Usage: 02-cloud-check-fast.sh [log path]
set -u
root=$(git rev-parse --show-toplevel)
log=${1:-$root/tmp/loop/3362-cloud-check-fast.log}
mkdir -p "$(dirname "$log")"
{
  git -C "$root" rev-parse HEAD
  python3 "$root/omnigent/skills/omnigent-agents/scripts/omnigent_agent.py" claude-cloud-run --checkout "$root" \
    -- mise run check-fast 2>&1
  echo "exit: $?"
} | tee "$log"
grep -qx "exit: 0" "$log"
