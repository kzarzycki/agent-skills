#!/usr/bin/env bash
set -euo pipefail

# Acceptance check for #3697: deterministic supervisor recovery & factory guards.
uv run pytest -q \
  omnigent/tests/test_omnigent_supervise_3697.py \
  omnigent/tests/test_omnigent_finish_delivered.py \
  omnigent/tests/test_omnigent_supervise_3195.py \
  omnigent/tests/test_omnigent_supervise_3580.py
