#!/bin/sh
# #4021 Before merge lines 4-5: no code, test or doc names the old variable, and every file holding the resolver's
# cache lookup is an `_installed.py`.
set -e
# the name split in two, so this check does not find itself
named=$(rg -l 'AGENT_SKILLS_''CHECKOUT' --glob '!**/CHANGELOG*' . || true)
[ -z "$named" ] || { echo "still named in: $named"; exit 1; }
inline=$(rg -l '"plugins" / "cache"' --glob '*.py' . | grep -v '/_installed\.py$' || true)
[ -z "$inline" ] || { echo "inline resolver copies: $inline"; exit 1; }
echo "no variable; resolver copies: $(rg -l '"plugins" / "cache"' --glob '*.py' . | wc -l) _installed.py files"
