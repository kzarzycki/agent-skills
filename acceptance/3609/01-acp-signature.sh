#!/usr/bin/env bash
set -euo pipefail
uv run pytest -q -p no:cacheprovider omnigent/tests/test_omnigent_acp_signature_3609.py omnigent/tests/test_omnigent_verifier_route.py -k "signature or agy_cloud or acp"
uv run pytest -q -p no:cacheprovider omnigent/tests/test_omnigent_agent.py -k "signature"
