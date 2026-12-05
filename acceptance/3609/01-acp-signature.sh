#!/usr/bin/env bash
set -euo pipefail
uv run pytest -q -p no:cacheprovider \
  omnigent/tests/test_omnigent_acp_signature_3609.py \
  omnigent/tests/test_omnigent_verifier_route.py \
  omnigent/tests/test_omnigent_verifier_routes_env_3132.py \
  omnigent/tests/test_omnigent_agy_quota_2919.py
uv run pytest -q -p no:cacheprovider omnigent/tests/test_omnigent_agent.py -k "signature"
