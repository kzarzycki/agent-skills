#!/bin/sh
# #4038: the verifier routes and the `gemini` harness alias are gone, one Before merge line per run: a verifier start's
# concrete harness fallback from agents.verifier (each candidate on its own model), the gate's same_family:
# when_unavailable against the Harnesses: record, cloud_verifier.py's --harness agy (--harness gemini refused), and the
# regression guard over product scripts and skill docs, with gemini kept as the model family and agy's quota bucket.
set -e
uv run pytest -q -p no:cacheprovider -n0 omnigent/tests/test_verifier_harness_fallback.py
uv run pytest -q -p no:cacheprovider -n0 gatekeeper/tests/test_approvals_same_family_harness.py
uv run pytest -q -p no:cacheprovider -n0 loop/tests/test_cloud_verifier_agy_harness.py
uv run pytest -q -p no:cacheprovider -n0 tests/test_no_gemini_harness_refs.py
