#!/bin/bash
# acceptance: live
# #4013 Before merge, run by hand on a host with the project's claude login, from a checkout of a pushed head: checks
# that the environment the loop config's cloud.env names (.agents/loop.yml) allows the five hosts mise needs, then runs this script with
# --in-vm through claude-cloud-run, so a fresh VM of that environment installs actionlint, zizmor, ghalint and java with
# mise, each into a fresh data and cache dir so nothing the environment's snapshot holds counts. The log's line 1 is the
# head, line 2 the command; it ends with the run's exit code. Usage: mise-install-in-cloud.sh [log path]
set -u
root=$(git rev-parse --show-toplevel)
if [ "${1:-}" = --in-vm ]; then
  # a cloud VM's session proxy sets this; anywhere else a pass would prove nothing about the VM
  [ "${CCR_AGENT_PROXY_ENABLED:-}" ] || { echo "not a claude-cloud VM: refusing"; exit 2; }
  w=$(mktemp -d); cd "$w" || exit 1
  command -v mise >/dev/null || npm install -g -s @jdxcode/mise >/dev/null 2>&1
  printf '[tools]\nactionlint = "1.7.12"\nzizmor = "1.27.0"\nghalint = "1.6.0"\njava = "temurin-25"\n' > mise.toml
  mise trust -q . >/dev/null 2>&1
  failed=0
  for t in actionlint zizmor ghalint java; do
    d=$(mktemp -d)
    MISE_DATA_DIR=$d/data MISE_CACHE_DIR=$d/cache MISE_YES=1 mise install "$t" >"$d/log" 2>&1; rc=$?
    echo "mise install $t: exit $rc"
    [ "$rc" = 0 ] || { failed=1; tail -5 "$d/log" | sed 's/^/    /'; }
  done
  exit $failed
fi
log=${1:-$root/tmp/loop/4013-mise-install.log}
mkdir -p "$(dirname "$log")"
scripts=$root/omnigent/skills/omnigent-agents/scripts
{
  git -C "$root" rev-parse HEAD
  echo "acceptance/4013/mise-install-in-cloud.sh"
  env=$(uv run -q --with PyYAML==6.0.3 python - "$root/agents/skills/orchestrating-agents/scripts" "$root" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import loop_config
print(loop_config.cloud_env(loop_config.load_config(sys.argv[2]))[0])
PY
)
  python3 - "$scripts" "$env" <<'PY' || { echo "exit: 3"; exit 3; }
import sys
sys.path.insert(0, sys.argv[1])
import claude_environments as ce
a = ce.headers()
env = ce.named(ce.environments(a), sys.argv[2]) or sys.exit(f"no environment {sys.argv[2]!r}")
net = ce.read(a, env["environment_id"])["config"].get("network_config") or {}
want = ["mise.run", "mise.jdx.dev", "mise-versions.jdx.dev", "mise-java.jdx.dev", "tuf-repo-cdn.sigstore.dev"]
missing = [h for h in want if h not in (net.get("allowed_hosts") or [])]
print(f"environment {sys.argv[2]} ({env['environment_id']}): default hosts {net.get('allow_default_hosts')}, missing {missing or 'none'}")
sys.exit(1 if missing or net.get("allow_default_hosts") is not True else 0)
PY
  python3 "$scripts/omnigent_agent.py" claude-cloud-run --checkout "$root" -- "bash acceptance/4013/mise-install-in-cloud.sh --in-vm" 2>&1
  echo "exit: $?"
} | tee "$log"
exit "$(tail -1 "$log" | sed -n 's/^exit: //p')"
