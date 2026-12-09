#!/bin/bash
# acceptance: live
# #4027 Before merge, run by hand on a host with the project's claude login, from a checkout of a pushed head. It makes
# a probe cloud environment whose setup script is the head's committed .claude/cloud-setup.sh, through
# claude_environments.apply (the pack's one route, so the probe allows mise's hosts as agent-skills-dev does), runs this
# script with --in-vm in a fresh VM of it through claude-cloud-run, and deletes the probe afterwards, so
# agent-skills-dev, which every worker shares, changes only after the merge. In the VM the setup log has no FAILED line
# and every pin of mise.toml resolves with `mise which`. The log's line 1 is the head, line 2 the command; it ends with
# the run's exit code. Usage: fresh-env-setup.sh [--model <id>] [log path]
set -u
root=$(git rev-parse --show-toplevel)
if [ "${1:-}" = --in-vm ]; then
  # a cloud VM's session proxy sets this; anywhere else a pass would prove nothing about the VM
  [ "${CCR_AGENT_PROXY_ENABLED:-}" ] || { echo "not a claude-cloud VM: refusing"; exit 2; }
  setup_log=/tmp/cloud-setup.log
  [ -r "$setup_log" ] || { echo "no $setup_log: the environment's setup script never ran in this VM"; exit 1; }
  echo "--- $setup_log"; cat "$setup_log"; echo "---"
  failed=0
  grep -q '^setup done' "$setup_log" || { echo "the setup never finished"; failed=1; }
  if grep -q FAILED "$setup_log"; then
    echo "FAILED lines:"; grep FAILED "$setup_log" | sed 's/^/    /'
    grep -B2 -A8 -i 'error' "$setup_log.out" 2>/dev/null | tail -40 | sed 's/^/    /'
    failed=1
  fi
  command -v mise >/dev/null || { echo "no mise on PATH"; exit 1; }
  cd "$root" || exit 1
  # each [tools] key of mise.toml, as the command it installs: python, node, uv, github:microsoft/apm -> apm, ...
  for key in $(sed -n '/^\[tools\]/,/^\[/{s/^"\{0,1\}\([^"= ]*\)"\{0,1\} *=.*/\1/p;}' mise.toml); do
    tool=${key##*[:/]}
    if found=$(mise which "$tool" 2>&1); then echo "mise which $tool: $found"
    else echo "mise which $tool: not resolved: $found"; failed=1
    fi
  done
  exit $failed
fi
model=""
if [ "${1:-}" = --model ]; then
  model=${2:?--model needs a value}
  shift 2
fi
log=${1:-$root/tmp/loop/4027-fresh-env-setup.log}
mkdir -p "$(dirname "$log")"
scripts=$root/omnigent/skills/omnigent-agents/scripts
{
  git -C "$root" rev-parse HEAD
  echo "acceptance/4027/fresh-env-setup.sh${model:+ --model $model}"
  python3 - "$scripts" "$root" "$model" <<'PY'
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import claude_environments as ce
import omnigent_agent as oa

root = Path(sys.argv[2])
model = sys.argv[3]
head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
found = ce.committed_script(root, ".claude/cloud-setup.sh")
if not found:
    sys.exit("HEAD has no committed .claude/cloud-setup.sh")
path, script = found
name = f"agent-skills-probe-4027-{head[:8]}-{int(time.time())}"
auth = ce.headers()
if ce.named(ce.environments(auth), name):
    sys.exit(f"an environment {name!r} is already there: refusing to touch it")
action, env_id = ce.apply(auth, name, script, f"Probe of #4027: {path} at {head[:12]}, deleted after its run")
if action != "created" or env_id == "?":
    sys.exit(f"apply {name!r}: {action} {env_id}, not a new environment")
print(f"created probe environment {name} ({env_id}) from {path} at {head[:12]}", flush=True)
code = 3
try:
    # claude-cloud-run starts its session in the environment loop.md's Cloud worker line names: here, the probe
    line = oa.cloud_worker(oa.project_loop(root))
    oa.cloud_worker = lambda _loop: oa.CloudWorker(line.agent if line else "claude-cloud", line.gate if line else "", name)
    oa.resolve_environment = lambda env, _repo: (env_id, name) if env == name else sys.exit(f"asked for {env!r}")
    code = oa.cloud_run(
        root,
        "bash acceptance/4027/fresh-env-setup.sh --in-vm",
        3600,
        lambda argv: oa.command(argv + (["--model", model] if model else []), {}),
    )
except oa.Fail as e:
    print(e, flush=True)
    code = getattr(e, "code", 1) or 1
finally:
    try:
        ce.call(f"/v1/environment_providers/{env_id}/delete", {}, auth)
        print(f"deleted probe environment {name} ({env_id})", flush=True)
    except ce.Refused as e:
        print(f"probe environment {name} ({env_id}) is still there, delete it by hand: {e}", flush=True)
        code = code or 4
sys.exit(code)
PY
  echo "exit: $?"
} 2>&1 | tee "$log"
exit "$(tail -1 "$log" | sed -n 's/^exit: //p')"
