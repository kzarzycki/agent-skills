#!/bin/sh
# #3428: a pack bump and the deletion of a removed policy key land in one PR. In a real git repo whose origin/main
# policy still sets `loop.delegate: all` and whose branch deletes it, `check setup` exits 0, and project(), which
# reads origin/main's copy, parses it with one `ignored:` line naming the key. A branch that still sets the key is
# refused by `check setup`, naming it, whatever main sets. Synthetic repo in a temp folder; nothing is pushed anywhere.
set -eu
pack=$(git rev-parse --show-toplevel)
scripts=$pack/gatekeeper/skills/gatekeeper/scripts
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
policy() { # $1: extra lines under `loop:`
  printf '# Gatekeeper\n\n## Policy\n\n```yaml\nloop:\n  cap: 3\n%s```\n' "$1"
}
git init -q --bare -b main "$work/origin.git"
git init -q -b main "$work/repo"
cd "$work/repo"
git config user.email test@example.com
git config user.name test
git config commit.gpgsign false
git remote add origin "$work/origin.git"
mkdir -p docs/agents
policy '  delegate: all
' > docs/agents/gatekeeper.md
git add -A && git commit -qm "main: the policy still sets loop.delegate"
git push -q origin main 2>/dev/null
git checkout -qb bump
policy '' > docs/agents/gatekeeper.md
git commit -qam "bump: delete loop.delegate"
unset GATEKEEPER_POLICY_FROM_WORKING_TREE
export GH_TOKEN=none GH_HOST=github.invalid  # no forge: check setup's GitHub reads say nothing

uv run "$scripts/approvals.py" check setup > setup.out 2> setup.err || { cat setup.out setup.err; echo "FAIL: check setup refused the branch that deletes the key"; exit 1; }
if grep -q 'loop.delegate' setup.out; then cat setup.out; echo "FAIL: check setup named the key the branch deleted"; exit 1; fi
echo "ok: check setup exits 0 on the branch that deletes the key"

uv run -q --with PyYAML==6.0.3 python - "$scripts" > project.out 2> project.err <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import gatekeeper
_, policy = gatekeeper.project()
read = gatekeeper.settings(policy)  # a second read in the same run says nothing more
assert "delegate" not in read and read["cap"] == 3, read
print("parsed:", sorted(read))
PY
lines=$(grep -c "^ignored: gatekeeper.md's \`loop.delegate\` is gone (#3181)" project.err || true)
if [ "$lines" != 1 ]; then cat project.out project.err; echo "FAIL: project() printed $lines ignored: lines for loop.delegate, not 1"; exit 1; fi
echo "ok: project() reads origin/main's policy with one ignored: line"

policy '  delegate: all
' > docs/agents/gatekeeper.md
if uv run "$scripts/approvals.py" check setup > strict.out 2> strict.err; then cat strict.out strict.err; echo "FAIL: check setup passed a branch that sets the key"; exit 1; fi
grep -q "\`loop.delegate\` is gone (#3181)" strict.out || { cat strict.out strict.err; echo "FAIL: check setup's refusal does not name the key"; exit 1; }
echo "ok: check setup refuses the branch that keeps the key, naming it"
