#!/usr/bin/env bash
# #1601 Acceptance line 1: cloud-lead.md holds the Cloud lead section of seven points, each holding its own load-bearing terms;
# lead.md's opening points to it, and a cloud lead's brief inlines it while a host lead's does not.
# Usage: 01-cloud-lead-section.sh [cloud-lead.md] [lead.md]   (default: the real files)
set -euo pipefail
f=${1:-loop/skills/engineering-loop/cloud-lead.md}
lead=${2:-loop/skills/engineering-loop/lead.md}
fail=0
miss() { echo "$1" >&2; fail=1; }

n=$(grep -c -x -F '# Cloud lead' "$f" || true)
[ "$n" = 1 ] || miss "'# Cloud lead' must appear exactly once (found $n)"

head -n 20 "$lead" | grep -q -F '[cloud-lead.md](cloud-lead.md)' || miss "lead.md's opening: pointer to cloud-lead.md is missing"
grep -q -x -F '## Cloud lead' "$lead" && miss "lead.md still holds the Cloud lead section a host lead never acts on"

# Each point on one line, newlines turned into spaces: a point starts at "<k>. **" in column 0 and
# runs to the next such line or the section's end (the next "**Waiting.**" or heading).
mapfile -t points < <(awk '
  /^# Cloud lead$/ { on = 1; next }
  !on { next }
  /^\*\*Waiting\.\*\*/ || /^## / { exit }
  /^[0-9]+\. \*\*/ { if (cur != "") print cur; cur = $0; next }
  cur != "" && NF { cur = cur " " $0 }
  END { if (cur != "") print cur }
' "$f" | sed 's/  */ /g')

[ "${#points[@]}" = 7 ] || miss "Cloud lead must hold exactly 7 numbered points (found ${#points[@]})"

check() { # <point number> <term>...
  local k=$1; shift
  local p=${points[$((k - 1))]:-}
  case $p in "$k. **"*) ;; *) miss "point $k is missing"; return ;; esac
  for t in "$@"; do
    printf '%s\n' "$p" | grep -q -F -- "$t" || miss "point $k: missing '$t'"
  done
}

check 1 'claude-cloud' '/root/.ccr/README.md'
check 2 'placement: child' 'permission_mode' 'sys_session_update(archived: true)' '8,000'
check 3 'required_capabilities' 'subscribe: true' 'sys_session_message' 'cloud_verifier.py verify' '--harness claude'
check 4 'sys_session_subscribe' 'sys_pr_watch' 'loop:dequeued' 'wait-for --pr'
check 5 '## Lead state' 'created_by_session_id' 'Never write a session id' 'git fetch' "turn's start"
check 6 '#1597' 'USER NEEDED'
check 7 'sys_session_message' 'sys_session_send' 'parent'

# Point 2 must pair backticked `bypassPermissions` with the parent's `permission_mode` condition and backticked
# `auto` with the `otherwise` fallback (not a bare substring like 'automatically', not swapped modes, and not negated).
check_permission_mode() {
  printf '%s\n' "$1" | grep -q -E '`permission_mode`, `bypassPermissions` when your `permission_mode` is (that|`bypassPermissions`) and `auto` otherwise'
}
p2=${points[1]:-}
if check_permission_mode "$p2"; then
  if check_permission_mode "$(printf '%s\n' "$p2" | sed 's/`bypassPermissions`/__TMP__/g; s/`auto`/`bypassPermissions`/g; s/__TMP__/`auto`/g')"; then
    miss "point 2 self-check: swapped bypassPermissions/auto modes must fail"
  fi
  if check_permission_mode "$(printf '%s\n' "$p2" | sed 's/`auto` otherwise/automatically use default otherwise/')"; then
    miss "point 2 self-check: 'automatically use default otherwise' must fail"
  fi
  if check_permission_mode "$(printf '%s\n' "$p2" | sed 's/when your `permission_mode` is /when your `permission_mode` is not /')"; then
    miss "point 2 self-check: negated 'is not that' condition must fail"
  fi
  if check_permission_mode "$(printf '%s\n' "$p2" | sed 's/`bypassPermissions` when /`bypassPermissions` except when /')"; then
    miss "point 2 self-check: negated 'except when' condition must fail"
  fi
else
  miss "point 2: permission_mode must set \`bypassPermissions\` when your \`permission_mode\` is that and \`auto\` otherwise"
fi

# Point 3 sends the worker the verifier brief with sys_session_message; sys_session_send may appear
# only after a "reaches only" clause, as the reason it is not used.
p3=${points[2]:-}
before=${p3%%reaches only*}
if printf '%s\n' "$before" | grep -q -F 'sys_session_send'; then
  miss "point 3: sys_session_send named as the tool to send the worker (a sibling is not a child)"
fi

# Point 3 names the verifier brief command that exists (loop.py brief), not the retired approvals.py one.
printf '%s\n' "$p3" | grep -q -F 'loop.py brief' || miss "point 3: 'loop.py brief' is missing"
if printf '%s\n' "$p3" | grep -q -F 'approvals.py brief'; then miss "point 3: names approvals.py brief, which no longer exists"; fi

# The opening paragraph must not tell a cloud lead to end a sibling worker with sys_session_close
# (point 2: it works on a child); the opening paragraph need not name it.
if head -n 20 "$f" | grep -F 'sys_session_close' | grep -q -v -F 'refuses'; then
  miss "opening paragraph: sys_session_close named without saying it refuses a sibling"
fi
head -n 20 "$f" | grep -q -F 'sys_session_update(archived: true)' || miss "opening paragraph: the archive instruction 'sys_session_update(archived: true)' is missing"

# Point 4 replaces lead.md's **Waiting.** paragraph, which must exist there.
grep -q '^\*\*Waiting\.\*\*' "$lead" || miss "point 4 points to lead.md's **Waiting.** paragraph, which is missing"
printf '%s\n' "${points[3]:-}" | grep -q -F "lead.md's *Waiting*" || miss "point 4: must name lead.md's *Waiting*"

# A cloud lead's brief inlines the section; a host lead's never carries it (omnigent_agent.role_line).
if [ -z "${1:-}" ]; then
  python3 - "$lead" <<'PY' || miss "role_line: a cloud lead's brief must inline cloud-lead.md and a host lead's must not"
import importlib.util, sys
spec = importlib.util.spec_from_file_location("oa", "omnigent/skills/omnigent-agents/scripts/omnigent_agent.py")
oa = importlib.util.module_from_spec(spec); spec.loader.exec_module(oa)
lead = sys.argv[1]
assert "# Cloud lead" in oa.role_line(lead, True, cloud=True)
assert "# Cloud lead" not in oa.role_line(lead, True) and "# Cloud lead" not in oa.role_line(lead, False)
PY
fi
exit "$fail"
