#!/bin/sh
# #5470: evidence-only Codex re-verify on an unchanged PR head after SATISFIED: no + newly created trusted
# PR evidence comment, with fail-closed validation across verifier_pass, cloud_verifier, and omnigent_agent.
set -e
exec uv run pytest -q -p no:cacheprovider \
  loop/tests/test_verifier_pass_3003.py \
  loop/tests/test_cloud_verifier_codex_2870.py \
  omnigent/tests/test_omnigent_codex_verifier_2870.py \
  omnigent/tests/test_omnigent_second_codex_pass_2987.py \
  -k 5470
