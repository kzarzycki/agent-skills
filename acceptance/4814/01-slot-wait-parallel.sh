#!/bin/sh
# #4814 Before merge: the two slot-wait tests pass alone, then as 8 copies at once on one host, where a fixed
# 1.5 s hold used to count fewer than three waiting lines.
set -e
k='repeats_its_waiting'
uv run pytest -q -p no:cacheprovider -n 0 gatekeeper/tests/test_slot_wait_says.py -k "$k"
pids=''
for i in 1 2 3 4 5 6 7 8; do
  uv run pytest -q -p no:cacheprovider -n 0 gatekeeper/tests/test_slot_wait_says.py -k "$k" >/dev/null 2>&1 &
  pids="$pids $!"
done
failed=0
for p in $pids; do wait "$p" || failed=$((failed + 1)); done
echo "parallel copies failed: $failed of 8"
[ "$failed" -eq 0 ]
