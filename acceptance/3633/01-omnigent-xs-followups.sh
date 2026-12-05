#!/usr/bin/env bash
set -euo pipefail

# Acceptance check for #3633, #3652, #3653
uv run pytest -q omnigent/tests/test_omnigent_agent.py -k "commonmark or empty_span or blank_code"
uv run pytest -q omnigent/tests/test_omnigent_launch_dir.py omnigent/tests/test_omnigent_remote_report_3605.py
