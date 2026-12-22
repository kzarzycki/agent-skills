#!/usr/bin/env bash
set -euo pipefail
uv run pytest -q loop/tests/test_verifier_metrics.py
