#!/bin/sh
# #4021 Before merge lines 4-5: no code, test or doc names the old variable, and every file holding the resolver's
# cache lookup is an `_installed.py`.
set -e
# the name split in two, so this check does not find itself; skip deployed .agents/.claude copies from the previous tag
named=$(git grep -l 'AGENT_SKILLS_''CHECKOUT' -- ':!*CHANGELOG*' ':!.agents/*' ':!.claude/*' || true)
[ -z "$named" ] || { echo "still named in: $named"; exit 1; }
copies=$(git grep -l '"plugins" / "cache"' -- '*.py' ':!.agents/*' ':!.claude/*')
inline=$(printf '%s\n' "$copies" | grep -v '/_installed\.py$' || true)
[ -z "$inline" ] || { echo "inline resolver copies: $inline"; exit 1; }
count=$(printf '%s\n' "$copies" | wc -l | tr -d ' ')
[ "$count" -gt 0 ] || { echo "no _installed.py resolver files found"; exit 1; }
echo "no variable; resolver copies: $count _installed.py files"
