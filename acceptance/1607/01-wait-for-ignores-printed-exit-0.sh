#!/usr/bin/env bash
# A detached command that prints `exit 0` and keeps sleeping does not end `wait-for --log --pid` early (#1607).
set -euo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d)
rec="$work/job.json"
log="$work/job.log"
pidfile="$work/job.pid"

cleanup() {
  if [ -f "$rec" ]; then
    python3 "$repo/agents/skills/orchestrating-agents/scripts/job.py" stop --record "$rec" >/dev/null 2>&1 || true
  fi
  rm -rf "$work"
}
trap cleanup EXIT

python3 "$repo/agents/skills/orchestrating-agents/scripts/job.py" start \
  --record "$rec" \
  --log "$log" \
  --pid-file "$pidfile" \
  -- sh -c 'echo "exit 0"; sleep 30' >/dev/null

# Wait until the command has actually printed `exit 0` into the log.
for _ in $(seq 50); do
  if [ -f "$log" ] && grep -qx 'exit 0' "$log"; then
    break
  fi
  sleep 0.1
done
grep -qx 'exit 0' "$log"

set +e
out=$(python3 "$repo/omnigent/skills/omnigent-agents/scripts/omnigent_agent.py" \
  wait-for --log "$log" --pid "$pidfile" --budget 5)
rc=$?
set -e

if [ "$rc" -ne 6 ]; then
  echo "expected exit 6 (still running), got $rc; output:" >&2
  echo "$out" >&2
  exit 1
fi
first_line=$(printf '%s\n' "$out" | head -n 1)
if [ "$first_line" != "still running" ]; then
  echo "expected first line 'still running', got '$first_line'" >&2
  exit 1
fi
