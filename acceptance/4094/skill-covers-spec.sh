#!/bin/sh
# #4094: the bold-spike skill states each spec point, and its checklist has a line for each.
set -eu
root=$(git rev-parse --show-toplevel)
d=$root/research/skills/bold-spike
fail=0
check() { # file, label, pattern
  if grep -qiE "$3" "$1"; then echo "ok   $2 ($(basename "$1"))"; else echo "MISS $2 ($(basename "$1"))"; fail=1; fi
}
for f in "$d/SKILL.md" "$d/references/checklist.md"; do
  check "$f" "1 scope wide" "beyond|never a limit"
  check "$f" "2 adopt before build" "audit"
  check "$f" "3 cross-family peer" "highest effort"
  check "$f" "3 direct debate" "relay"
  check "$f" "4 overlap matrix" "conflict"
  check "$f" "5 live prototype" "real data"
  check "$f" "5 private network" "private network"
  check "$f" "6 visual report" "diagram"
  check "$f" "7 use-case catalogue" "use-case catalogue"
  check "$f" "8 brief template" "brief"
  check "$f" "9 nested sessions" "top-level"
done
t=$d/references/brief-template.md
check "$t" "template peer slot" "antigravity-native-ui"
check "$t" "template debate" "sys_session_message"
check "$t" "template nesting" "nested"
exit $fail
