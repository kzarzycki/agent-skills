#!/usr/bin/env bash
set -euo pipefail

# Acceptance check for #3633
uv run pytest -q omnigent/tests/test_omnigent_agent.py -k "commonmark or empty_span or blank_code"
