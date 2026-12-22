#!/usr/bin/env bash
set -euo pipefail

# Acceptance check for #3652
uv run pytest -q omnigent/tests/test_omnigent_launch_dir.py
