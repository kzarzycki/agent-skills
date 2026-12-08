#!/usr/bin/env bash
set -euo pipefail
uv run pytest -q gatekeeper/tests/test_verifier_metrics.py
