#!/bin/sh
# #5009: an agent starts only on a harness `harnesses:` allows, else only on the invoking one. The driver's five Before
# merge lines are in the first file, cloud_verifier.py's in the second.
set -e
unset CLAUDECODE CODEX_THREAD_ID
uv run pytest -q -p no:cacheprovider -n0 omnigent/tests/test_harness_allow.py
uv run pytest -q -p no:cacheprovider -n0 loop/tests/test_harness_allow.py
