#!/bin/sh
# #4240 Before merge line 1: .gatekeeper.yml `targets:` resolve per PR base (exact over glob, deep-merged over the
# defaults, read from origin/<base>) for a project/* -> dev -> main topology, with `loop.spec_required: false` keeping
# every other merge gate; then the real CLI (`approvals.py check policy`) reads a clone's origin entry for its base.
set -e
root=$(pwd)
uv run pytest -q -p no:cacheprovider gatekeeper/tests/test_approvals_target_policies.py gatekeeper/tests/test_gatekeeper_yml.py
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git init -q --bare -b main "$work/origin.git"
git init -q -b main "$work/repo"
cd "$work/repo"
git config user.email loop@example.com && git config user.name loop && git config commit.gpgsign false
git remote add origin "$work/origin.git"
printf 'loop:\n  cap: 3\ntargets:\n  dev:\n    loop: {spec_required: false}\n  "release/*":\n    loop: {cap: 1}\n' > .gatekeeper.yml
git add -A && git commit -qm policy && git push -q origin main main:dev main:release/1
git fetch -q origin && git remote set-head origin main
git switch -qc feature origin/dev
printf 'loop:\n  required: false\n' > .gatekeeper.yml && git commit -qam weaken
out=$(uv run "$root/gatekeeper/skills/gatekeeper/scripts/approvals.py" check policy 2>&1)
echo "$out"
case "$out" in *"policy: this pack reads the base's .gatekeeper.yml"*) ;; *) echo "FAIL: check policy" >&2; exit 1 ;; esac
printf 'targets:\n  dev:\n    targets: {}\n' > .gatekeeper.yml && git commit -qam nested && git push -q origin HEAD:main
git fetch -q origin
if uv run "$root/gatekeeper/skills/gatekeeper/scripts/approvals.py" check policy > "$work/out" 2>&1; then
  cat "$work/out"; echo "FAIL: a nested targets: passed" >&2; exit 1
fi
grep -q "holds a \`targets:\` of its own" "$work/out" && echo "refused: $(grep -o 'holds a .targets:. of its own' "$work/out")"
