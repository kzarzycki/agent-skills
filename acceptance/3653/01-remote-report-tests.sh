#!/usr/bin/env bash
set -euo pipefail

# Acceptance check for #3653
uv run pytest -q omnigent/tests/test_omnigent_remote_report_3605.py
