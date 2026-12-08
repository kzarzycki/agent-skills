#!/bin/sh
# #3747 Before merge: a scratch project installed and compiled with APM 0.39.2 against this branch's `engineering`
# and `loop` packages has no `@apm_modules/…` import in its `CLAUDE.md` and none of the notes' text in its
# `CLAUDE.md` or `AGENTS.md`.
# Usage: acceptance/3747/01-package-notes-not-imported.sh [<git revision>]  (default HEAD; `origin/main` before the
# change shows the failure). Each package is copied as its root files (its apm.yml, notes, README, changelog), since
# APM's compile imports only a package's root CLAUDE.md; the skills and the Claude plugin manifest stay out, as does
# each package's dependency list: those are other packages of this repo, which tests/test_package_notes.py keeps free
# of a root CLAUDE.md, and fetching them would test GitHub.
set -eu
rev="${1:-HEAD}"
repo="$(git rev-parse --show-toplevel)"
apm="$(cd "$repo" && mise which apm)"
"$apm" --version | grep -q ' 0\.39\.2 ' || { echo "FAIL: needs apm 0.39.2, got: $("$apm" --version)"; exit 1; }
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir "$work/pkgs" "$work/proj"
git -C "$repo" archive "$rev" engineering loop | tar -x -C "$work/pkgs"
for p in engineering loop; do
  find "$work/pkgs/$p" -mindepth 1 -maxdepth 1 -type d -exec rm -rf {} +
  python3 - "$work/pkgs/$p/apm.yml" <<'PY'
import sys, yaml
path = sys.argv[1]
data = yaml.safe_load(open(path))
data["dependencies"] = {"apm": [], "mcp": []}
yaml.safe_dump(data, open(path, "w"))
PY
done
cat > "$work/proj/apm.yml" <<YML
name: scratch
version: 1.0.0
targets:
- claude
- codex
dependencies:
  apm:
  - $work/pkgs/engineering
  - $work/pkgs/loop
  mcp: []
YML
# A consumer's own instruction, as every real one has: with none, apm writes no CLAUDE.md to check.
mkdir -p "$work/proj/.apm/instructions"
cat > "$work/proj/.apm/instructions/project.instructions.md" <<'MD'
---
description: The scratch project's own rule
applyTo: "**"
---

# Scratch project

Run the project's tests before a commit.
MD
cd "$work/proj"
git init -q
"$apm" install >"$work/install.log" 2>&1 || { cat "$work/install.log"; echo "FAIL: apm install"; exit 1; }
"$apm" compile >"$work/compile.log" 2>&1 || { cat "$work/compile.log"; echo "FAIL: apm compile"; exit 1; }
[ -f CLAUDE.md ] || { echo "FAIL: apm compiled no CLAUDE.md"; exit 1; }
echo "--- scratch project CLAUDE.md ($rev):"
cat CLAUDE.md
fail=0
if grep -n '@apm_modules/' CLAUDE.md; then
  echo "FAIL: CLAUDE.md imports a file of an installed package"
  fail=1
fi
# The notes' text: every line of the packages' root notes (CLAUDE.md before the change, AGENTS.md after) of 30
# characters or more, plus each heading.
for p in engineering loop; do
  for notes in "$work/pkgs/$p/CLAUDE.md" "$work/pkgs/$p/AGENTS.md"; do
    [ -f "$notes" ] || continue
    awk 'length($0) >= 30 || /^# /' "$notes" > "$work/lines"
    for out in CLAUDE.md AGENTS.md; do
      [ -f "$out" ] || continue
      if grep -qFxf "$work/lines" "$out"; then
        echo "FAIL: $out holds text of $p's notes"
        fail=1
      fi
    done
  done
done
for p in engineering loop; do
  [ -f "$work/pkgs/$p/AGENTS.md" ] || { echo "FAIL: $p has no AGENTS.md notes"; fail=1; }
done
[ "$fail" = 0 ] && echo "PASS: no package import and none of the notes' text in the scratch project's CLAUDE.md or AGENTS.md"
exit "$fail"
