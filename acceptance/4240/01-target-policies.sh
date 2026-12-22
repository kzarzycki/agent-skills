#!/bin/sh
# #4240 Before merge line 1: .gatekeeper.yml `branches:` (`targets:` until #4755) resolve per PR base (exact over glob, deep-merged over the
# defaults, read from origin/<base>) for a project/* -> dev -> main topology, with `spec.required: false` keeping
# every other merge gate; then the real CLI (`approvals.py check policy`) reads a clone's origin entry for its base.
set -e
root=$(pwd)
uv run pytest -q -p no:cacheprovider gatekeeper/tests/test_approvals_target_policies.py tests/test_gatekeeper_yml.py
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git init -q --bare -b main "$work/origin.git"
git init -q -b main "$work/repo"
cd "$work/repo"
git config user.email loop@example.com && git config user.name loop && git config commit.gpgsign false
git remote add origin "$work/origin.git"
printf 'spec:\n  auto: true\nbranches:\n  dev:\n    spec: {required: false}\n  "release/*":\n    land: {require_trail: false}\n' > .gatekeeper.yml
git add -A && git commit -qm policy && git push -q origin main main:dev main:release/1
git fetch -q origin && git remote set-head origin main
git switch -qc feature origin/dev
printf 'land:\n  require_trail: false\n' > .gatekeeper.yml && git commit -qam weaken
out=$(uv run "$root/gatekeeper/skills/gatekeeper/scripts/approvals.py" check policy 2>&1)
echo "$out"
case "$out" in *"policy: this pack reads the base's .gatekeeper.yml"*) ;; *) echo "FAIL: check policy" >&2; exit 1 ;; esac
printf 'branches:\n  dev:\n    branches: {}\n' > .gatekeeper.yml && git commit -qam nested && git push -q origin HEAD:main
git fetch -q origin
if uv run "$root/gatekeeper/skills/gatekeeper/scripts/approvals.py" check policy > "$work/out" 2>&1; then
  cat "$work/out"; echo "FAIL: a nested branches: passed" >&2; exit 1
fi
grep -q "holds a \`branches:\` of its own" "$work/out" && echo "refused: $(grep -o 'holds a .branches:. of its own' "$work/out")"
