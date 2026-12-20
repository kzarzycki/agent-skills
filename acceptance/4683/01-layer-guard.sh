#!/bin/sh
# #4683 Before merge line 1: adding `omnigent` to any file under gatekeeper/ except its CHANGELOG makes the layer test
# fail. The layer test passes on this tree; then, in a copy of HEAD's tree, a line naming Omnigent is added to a
# gatekeeper script, a doc and a test in turn, and the guard must fail naming that file and line, while the same line
# in gatekeeper/CHANGELOG.md passes.
root=$(git rev-parse --show-toplevel) || exit 1
cd "$root" || exit 1
uv run pytest -q -p no:cacheprovider -n0 tests/test_skill_layers.py || exit 1
tmp=$(mktemp -d) || exit 1
trap 'rm -rf "$tmp"' EXIT
git archive HEAD | tar -x -C "$tmp" || exit 1
guard() {
  (cd "$tmp" && uv run --project "$root" pytest -q -p no:cacheprovider -n0 \
    tests/test_skill_layers.py -k test_the_gatekeeper_names_no_agent_runner 2>&1)
}
for file in gatekeeper/skills/gatekeeper/scripts/gatekeeper.py gatekeeper/skills/gatekeeper/policy.md \
  gatekeeper/tests/test_host_capabilities.py; do
  cp "$tmp/$file" "$tmp/$file.orig"
  printf '%s\n' '# asks Omnigent' >>"$tmp/$file"
  if out=$(guard); then
    echo "the layer test passed with Omnigent named in $file" >&2
    exit 1
  fi
  printf '%s\n' "$out" | grep -q "$file:[0-9]*: # asks Omnigent" || {
    printf '%s\n' "$out" >&2
    echo "the failure does not name $file and its line" >&2
    exit 1
  }
  mv "$tmp/$file.orig" "$tmp/$file"
  echo "refused: Omnigent named in $file"
done
printf '%s\n' '- asks Omnigent' >>"$tmp/gatekeeper/CHANGELOG.md"
guard >/dev/null || { echo "the layer test failed on gatekeeper/CHANGELOG.md, which is exempt" >&2; exit 1; }
echo "gatekeeper/CHANGELOG.md may name it"
