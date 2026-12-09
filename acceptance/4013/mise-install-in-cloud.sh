#!/bin/bash
# #4013 Before merge: run inside a fresh claude-cloud VM of an environment the pack made. Each of actionlint, zizmor,
# ghalint and java installs with mise into a fresh data and cache dir, so nothing the environment's snapshot holds
# counts; prints one exit code per tool and exits 0 only when all four are 0.
set -u
w=$(mktemp -d); cd "$w" || exit 1
command -v mise >/dev/null || npm install -g -s @jdxcode/mise >/dev/null 2>&1
cat > mise.toml <<'EOF'
[tools]
actionlint = "1.7.12"
zizmor = "1.27.0"
ghalint = "1.6.0"
java = "temurin-25"
EOF
mise trust -q . >/dev/null 2>&1
failed=0
for t in actionlint zizmor ghalint java; do
  d=$(mktemp -d)
  MISE_DATA_DIR=$d/data MISE_CACHE_DIR=$d/cache MISE_YES=1 mise install "$t" >"$d/log" 2>&1; rc=$?
  echo "mise install $t: exit $rc"
  [ "$rc" = 0 ] || { failed=1; tail -5 "$d/log" | sed 's/^/    /'; }
done
exit $failed
