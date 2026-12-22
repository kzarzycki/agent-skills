#!/bin/sh
# #4681 Before merge line 1: the moved scripts' tests pass in engineering-loop. Narrowed from `uv run pytest loop/` to the
# moved tests, the shared predicate's callers and the plan-due check that moved to `loop.py claim --pr`; the scripts are
# gone from the gatekeeper skill.
root=$(git rev-parse --show-toplevel) || exit 1
for name in verifier_pass.py verifier_metrics.py loop_metrics.py; do
  if [ -e "$root/gatekeeper/skills/gatekeeper/scripts/$name" ]; then
    echo "gatekeeper still ships scripts/$name" >&2
    exit 1
  fi
  [ -f "$root/loop/skills/engineering-loop/scripts/$name" ] || { echo "engineering-loop lacks scripts/$name" >&2; exit 1; }
done
cd "$root" || exit 1
exec uv run pytest -q -p no:cacheprovider loop/tests/test_verifier_pass_3003.py loop/tests/test_verifier_metrics.py \
  loop/tests/test_loop_metrics.py loop/tests/test_cloud_verifier_codex_2870.py loop/tests/test_loop_claim_plan_4681.py \
  omnigent/tests/test_omnigent_codex_verifier_2870.py
