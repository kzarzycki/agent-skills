#!/bin/sh
# #4237 Before merge lines 1 to 3: every skill has a valid plane and the DAG edges are enforced
# (tests/test_skill_layers.py), and docs/layers.md documents the six-plane table, the hooks package
# `gatekeeper-hooks` (renamed from `engineering-hooks`, in `adapters`) and the repo-policy vs machine-runtime
# boundary that puts host resource management (`heavy_slot`, `job.py`) in `adapters`.
set -e
note=docs/layers.md
uv run pytest -q -p no:cacheprovider tests/test_skill_layers.py

for plane in craft enforcement adapters flow supervision tooling; do
  grep -q "^| \`$plane\` |" "$note" || { echo "FAIL: $note has no \`$plane\` row in the planes table"; exit 1; }
done
rows=$(awk '/^## Planes/{on=1;next} /^## /{on=0} on && /^\| `/' "$note" | wc -l)
[ "$rows" -eq 6 ] || { echo "FAIL: the planes table has $rows rows, not 6"; exit 1; }

grep -q '^| `gatekeeper-hooks` | `adapters` |.*`engineering-hooks`' "$note" ||
  { echo "FAIL: the package map has no \`gatekeeper-hooks\` (adapters, renamed from engineering-hooks) row"; exit 1; }

boundary=$(awk '/^## Repo policy and machine runtime/{on=1;next} /^## /{on=0} on' "$note")
for word in '`heavy_slot`' '`job.py`' '`adapters`' '`.gatekeeper.yml`'; do
  printf '%s\n' "$boundary" | grep -qF "$word" || { echo "FAIL: the policy-vs-runtime section lacks $word"; exit 1; }
done
echo "ok: six planes, hooks package and the policy-vs-runtime boundary are documented"
