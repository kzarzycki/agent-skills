#!/usr/bin/env bash
set -euo pipefail
# labels.py creates risk:critical
uv run pytest -q github/tests -k risk_critical
